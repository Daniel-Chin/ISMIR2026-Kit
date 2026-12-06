"""
Uploads the session recordings (mp4) under the recordings folder to YouTube as unlisted videos.
Skips posters/, posters-trimmed/, poster_compressed/ and folders starting with dont_upload. Each video is titled by its
folder and its description records the source path, so reruns skip what is already uploaded.
uv run python -m scripts.less_generalizable.upload_recordings --dry-run
uv run python -m scripts.less_generalizable.upload_recordings
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from pathlib import Path

from tqdm import tqdm

from scripts.decorate_youtube_videos import (
    SafetyError, authenticate, enumerate_videos, identifier, legalize, legalize_title,
)
from utils.shared import load_site_config

RECORDINGS = Path('/home/dan/ismir2026/recordings')
EXCLUDED_DIRS = {'posters', 'posters-trimmed', 'poster_compressed'}
MARKER = 'ISMIR_RECORDING'


def find_recordings(root: Path) -> list[Path]:
    found = list[Path]()
    for path in sorted(root.rglob('*.mp4')):
        parts = path.relative_to(root).parts
        if parts[0] in EXCLUDED_DIRS or any(p.startswith('dont_upload') for p in parts):
            continue
        found.append(path)
    return found


def recorded_path(description: str) -> str | None:
    match = re.search(rf'(?:^|\n)---\n{MARKER}\npath: (.+)\Z', description)
    return match[1] if match else None


def render(root: Path, path: Path, siblings: int) -> tuple[str, str]:
    rel = path.relative_to(root)
    # The folder names the event; the Zoom file name only matters when a folder holds several.
    label = path.parent.name.replace('-', ' ') if path.parent != root else path.stem
    if siblings > 1:
        label += f' ({path.stem})'
    conf_name = load_site_config('./sitedata/')['name']
    title = legalize_title(f'{conf_name} - {label}')
    human = legalize(f'Recording of "{label}" at {conf_name}.', multiline=True)
    return title, f'{human}\n\n---\n{MARKER}\npath: {rel.as_posix()}'


def upload(youtube, title: str, description: str, path: Path) -> str:
    from googleapiclient.http import MediaFileUpload

    request = youtube.videos().insert(
        part='snippet,status',
        body={'snippet': {'title': title, 'description': description, 'categoryId': '28',
                          'defaultLanguage': 'en'},
              'status': {'privacyStatus': 'unlisted', 'selfDeclaredMadeForKids': False,
                         'license': 'creativeCommon'}},
        media_body=MediaFileUpload(str(path), chunksize=16 * 2**20, resumable=True))
    response = None
    while response is None:
        _, response = request.next_chunk()
    return identifier(response.get('id'), 'video ID')


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=RECORDINGS)
    parser.add_argument('--dry-run', action='store_true', help='List planned uploads; no auth or API calls')
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()

    recordings = find_recordings(root)
    per_dir = {p.parent: sum(q.parent == p.parent for q in recordings) for p in recordings}
    planned = {p: render(root, p, per_dir[p.parent]) for p in recordings}
    titles = [t for t, _ in planned.values()]
    if dupes := {t for t in titles if titles.count(t) > 1}:
        raise SafetyError(f'Duplicate titles: {sorted(dupes)}')

    youtube = None
    if args.dry_run:
        print('DRY RUN: not checking YouTube for existing uploads.')
        done = set[str]()
    else:
        youtube, _ = authenticate()
        done = {rel for v in enumerate_videos(youtube)
                if (rel := recorded_path(v['snippet']['description'])) is not None}
    todo = [p for p in recordings if p.relative_to(root).as_posix() not in done]
    print(f'{len(recordings)} recordings, {len(recordings) - len(todo)} already on YouTube, '
          f'{len(todo)} to upload as unlisted:')
    for path in todo:
        print(f'  {planned[path][0]}  <-  {path.relative_to(root)} ({path.stat().st_size / 2**20:.0f} MiB)')
    if args.dry_run or not todo:
        return 0
    if input(f'Upload these {len(todo)} videos? [y/N] ').strip().lower() != 'y':
        print('Nothing uploaded.')
        return 0
    for path in tqdm(todo, desc='Uploads', unit='video'):
        title, description = planned[path]
        video_id = upload(youtube, title, description, path)
        tqdm.write(f'COMPLETED upload: https://www.youtube.com/watch?v={video_id}  {title}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
