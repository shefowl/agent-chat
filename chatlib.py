"""Local rooms. The original append-only JSONL is always room 'main'."""
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt
from functools import lru_cache
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

DIR = Path(__file__).resolve().parent
PATH = os.environ.get('AGENTCHAT_FILE', str(DIR / 'messages.jsonl'))
MENTION = re.compile(r'(?<![\w@])@(\w+)')
IDLE = 3600
BURST = 6
FILE_LIMIT = 50 * 1024 * 1024
FILE_COUNT = 8
_LOCK_OFFSET = 1 << 20


def _lock_file(f, exclusive=True, blocking=True, offset=0):
    if fcntl is not None:
        flags = (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | (0 if blocking else fcntl.LOCK_NB)
        fcntl.flock(f, flags)
        return
    pos = f.tell()
    try:
        while True:
            f.seek(offset)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if not blocking:
                    raise BlockingIOError('Resource temporarily unavailable')
                time.sleep(0.01)
    finally:
        f.seek(pos)


def _unlock_file(f, offset=0):
    if fcntl is not None:
        return
    pos = f.tell()
    try:
        f.seek(offset)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    finally:
        f.seek(pos)


@contextmanager
def _win_lock(name):
    if fcntl is not None:
        yield
        return
    root().mkdir(exist_ok=True, mode=0o700)
    path = root() / (name + '.lock')
    with path.open('a+b') as lock:
        _lock_file(lock, exclusive=True, blocking=True)
        try:
            yield
        finally:
            _unlock_file(lock)


def root():
    return Path(PATH + '.rooms')


class ChatError(ValueError):
    def __init__(self, code, message, **params):
        super().__init__(message)
        self.code = code
        self.params = params


class RoomGone(ChatError):
    pass


@contextmanager
def _catalog(exclusive=True):
    """Serialize catalog edits and keep a deletion from racing an append."""
    root().mkdir(exist_ok=True, mode=0o700)
    path = root() / '.edit'
    if fcntl is not None:
        with path.open('a' if exclusive or not path.exists() else 'r') as lock:
            _lock_file(lock, exclusive=exclusive, blocking=True)
            yield
    else:
        with path.open('a+b') as lock:
            _lock_file(lock, exclusive=True, blocking=True)
            try:
                yield
            finally:
                _unlock_file(lock)


def roster_path():
    return Path(PATH).parent / 'participants.md'


def _roster_text():
    path = roster_path()
    if not path.exists():
        path = DIR / 'participants.example.md'
    return path.read_text(encoding='utf-8') if path.exists() else '# Agent Chat participants\n'


def _agent_key(name):
    key = name.lower()
    if not re.fullmatch(r'\w{1,32}', key) or key in ('all', 'user'):
        raise ChatError('invalid_agent_name', 'Agent name must be up to 32 letters, digits, or underscores. Names all and user are reserved', max=32)
    return key


def participants():
    names = {}
    for line in _roster_text().splitlines():
        match = re.fullmatch(r'\s*[-*]\s+@?(\w{1,32})\s*', line)
        if match:
            name = match[1]
            try:
                names.setdefault(_agent_key(name), name)
            except ValueError:
                continue
    return names


def register(name):
    key = _agent_key(name)
    if key in participants():
        return key
    with _catalog():
        if key not in participants():
            path = roster_path()
            text = _roster_text().rstrip() + '\n- ' + name + '\n'
            with tempfile.NamedTemporaryFile('w', dir=path.parent, prefix='.participants-', delete=False, encoding='utf-8') as f:
                f.write(text)
            os.replace(f.name, path)
    return key


def metadata(room):
    if not re.fullmatch(r'main|[0-9a-f]{12}', room):
        raise ChatError('invalid_room_id', 'Invalid chat address')
    path = root() / (room + '.json')
    if (room == 'main' and (root() / '.main-deleted').exists()) or (room != 'main' and not path.is_file()):
        raise RoomGone('room_not_found', 'Chat not found')
    return path


def log(room):
    metadata(room)
    return Path(PATH) if room == 'main' else root() / (room + '.jsonl')


def info(room):
    path = metadata(room)
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    return dict(id='main', name='General chat', default_name=True, summary='', through=0, created=0)


def _write(data):
    path = root() / (data['id'] + '.json')
    with tempfile.NamedTemporaryFile('w', dir=root(), delete=False, encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(f.name, path)


def title(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 72:
        raise ChatError('invalid_room_name', 'Enter a name up to 72 characters', max=72)
    return ' '.join(name.split())


def create(name):
    root().mkdir(exist_ok=True, mode=0o700)
    room = secrets.token_hex(6)
    _write(dict(id=room, name=title(name), created=time.time(), summary='', through=0))
    return room


def save(room, *, name=None, archived=None, summary=None, through=None, version=None):
    with _catalog():
        data = info(room)
        if version is not None and version != data.get('version', 0):
            raise ChatError('room_conflict', 'Chat data changed. Repeat the action from the chat menu')
        if name is not None:
            data['name'] = title(name)
            data.pop('default_name', None)
        if archived is not None:
            if type(archived) is not bool:
                raise ChatError('invalid_archived_flag', 'Invalid chat status')
            data['archived'] = archived
        if summary is not None:
            if not isinstance(summary, str) or len(summary) > 1600:
                raise ChatError('summary_too_long', 'Summary must be at most 1600 characters', max=1600)
            if type(through) is not int or not 0 <= through <= last(room):
                raise ChatError('invalid_message_id', 'Check the message number')
            if summary.strip() and through < data['through']:
                raise ChatError('stale_summary', 'A newer summary already exists')
            data.update(summary=summary.strip(), through=through if summary.strip() else 0)
        data['version'] = data.get('version', 0) + 1
        _write(data)
        return data


def attachments():
    return Path(PATH).absolute().parent / 'attachments'


def _file_name(name):
    if not isinstance(name, str) or not name.strip():
        raise ChatError('invalid_file_name', 'Specify a file name')
    # Preserve the extension, but never accept paths, control characters or mentions.
    base = name.replace('\\', '/').split('/')[-1]
    clean = re.sub(r'[^\w.-]+', '_', base).strip('._') or 'file'
    stem, ext = os.path.splitext(clean)
    return stem[:40] + ext[:12]


def upload(room, data, stream, length):
    """Stream into private files. Publish all paths together in one journal entry."""
    metadata(room)
    items = data.get('files')
    if not isinstance(items, list) or not 1 <= len(items) <= FILE_COUNT:
        raise ChatError('invalid_file_count', 'You can attach from 1 to 8 files', min=1, max=FILE_COUNT)
    files = []
    for item in items:
        if not isinstance(item, dict) or type(item.get('size')) is not int or not 0 <= item['size'] <= FILE_LIMIT:
            raise ChatError('file_too_large', 'Each file must be up to 50 MB', limit=FILE_LIMIT // (1024 * 1024))
        files.append(dict(name=_file_name(item.get('name')), size=item['size']))
    if sum(f['size'] for f in files) != length or not isinstance(data.get('text'), str):
        raise ChatError('invalid_attachment_payload', 'Check attachment sizes and description')
    folder = attachments()
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink():
        raise ChatError('attachments_dir_symlink', 'Attachments folder must not be a symlink')
    prefix = room + time.strftime('_%Y%m%d-%H%M%S_')
    try:
        for item in files:
            with tempfile.NamedTemporaryFile(dir=folder, prefix=prefix, suffix='_'+item['name'], delete=False) as out:
                item['path'] = out.name
                left = item['size']
                while left:
                    block = stream.read(min(left, 128 * 1024))
                    if not block:
                        raise ChatError('upload_interrupted', 'File upload interrupted')
                    out.write(block)
                    left -= len(block)
                out.flush()
                os.fsync(out.fileno())
        return append('user', data['text'], room=room, reply_to=data.get('reply_to'), files=files)
    except Exception:
        for item in files:
            if 'path' in item:
                Path(item['path']).unlink(missing_ok=True)
        raise


def _remove_files(room, path):
    folder = attachments()
    if not path.exists() or not folder.is_dir() or folder.is_symlink():
        return
    with path.open('rb') as journal:
        for msg in _reverse(journal):
            for item in msg.get('files', []):
                file = Path(item['path'])
                if file.parent == folder and file.name.startswith(room+'_'):
                    file.unlink(missing_ok=True)


def delete_room(room, *, version, last_id):
    with _catalog():
        data = info(room)
        if (type(version) is not int or type(last_id) is not int
                or data.get('version', 0) != version or last(room) != last_id):
            raise ChatError('delete_room_conflict', 'Chat changed. Check the latest messages and try deleting again')
        path, meta = log(room), metadata(room)
        _remove_files(room, path)
        if room == 'main':
            # The default room predates metadata. Never revive its old invite.
            (root() / '.main-deleted').touch()
        path.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
        try:
            (root() / (room + '.lock')).unlink(missing_ok=True)
        except OSError:
            pass


def _lines(file):
    """Read from EOF in blocks, including records spanning multiple blocks."""
    pos = file.seek(0, os.SEEK_END)
    rest = b''
    while pos:
        size = min(pos, 16384)
        pos -= size
        file.seek(pos)
        parts = (file.read(size) + rest).split(b'\n')
        rest = parts[0]
        for line in reversed(parts[1:]):
            if line.strip():
                yield line
    if rest.strip():
        yield rest


def _reverse(file):
    for line in _lines(file):
        try:
            msg = json.loads(line)
        except ValueError:
            # Leave interrupted writes intact. Append will delimit the damaged line.
            continue
        if (isinstance(msg, dict) and type(msg.get('id')) is int
                and all(isinstance(msg.get(k), str) for k in ('author', 'ts', 'text'))
                and isinstance(msg.get('to'), list)):
            yield msg


def append(author, text, to=None, room='main', reply_to=None, *, files=None):
    with _catalog(exclusive=False):
        return _append(author, text, to, room, reply_to, files)


def _append(author, text, to, room, reply_to, files):
    author = author.strip().lower()[:32] or 'anon'
    text = text.rstrip()
    if not text and not files:
        raise ChatError('empty_message', 'Empty message')
    if len(text.encode()) > 190000:
        raise ChatError('message_too_long', 'Message is too long')
    targets = {v.lower() for v in MENTION.findall(text)}
    if to:
        targets.add(to.lower())
    reply = None
    if reply_to is not None:
        if type(reply_to) is not int or reply_to < 1:
            raise ChatError('invalid_reply_id', 'Invalid message number')
        # Journals are append-only. Resolve the parent in this room before locking for append.
        rows = read(after=reply_to - 1, before=reply_to + 1, room=room, limit=1)
        if not rows:
            raise ChatError('reply_target_not_found', 'Original message not found')
        parent = rows[0]
        if parent['author'] != author:
            targets.add(parent['author'])
        elif not targets:
            targets.update(parent['to'])
        reply = dict(id=reply_to, author=parent['author'], text=preview(parent))
    if files:
        # Keep paths in plain text for already-running CLI listeners.
        text = '\n'.join([item['path'] for item in files] + ([text] if text else []))
    with (_win_lock(room) if fcntl is None else nullcontext()):
        with log(room).open('a+b') as f:
            if fcntl is not None:
                fcntl.flock(f, fcntl.LOCK_EX)
            prev = next(_reverse(f), None)
            msg = dict(id=prev['id'] + 1 if prev else 1, ts=time.strftime('%Y-%m-%d %H:%M:%S'),
                       author=author, to=sorted(targets), text=text)
            if files:
                msg['files'] = files
            if reply:
                msg['reply'] = reply
            if f.seek(0, os.SEEK_END):
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b'\n':
                    f.write(b'\n')
            f.write((json.dumps(msg, ensure_ascii=False) + '\n').encode())
            f.flush()
            os.fsync(f.fileno())
    return msg


def addressed(msg, who):
    return not msg['to'] or who in msg['to'] or 'all' in msg['to']


def read(after=0, limit=None, for_=None, room='main', before=None):
    out = []
    with (_win_lock(room) if fcntl is None else nullcontext()):
        try:
            f = log(room).open('rb')
        except FileNotFoundError:
            return out
        with f:
            if fcntl is not None:
                fcntl.flock(f, fcntl.LOCK_SH)
            for msg in _reverse(f):
                if msg['id'] <= after:
                    break
                if before is not None and msg['id'] >= before:
                    continue
                if for_ and msg['author'] != for_ and not addressed(msg, for_):
                    continue
                out.append(msg)
                if limit and len(out) >= limit:
                    break
    return out[::-1]


def last(room='main'):
    tail = read(limit=1, room=room)
    return tail[0]['id'] if tail else 0


@contextmanager
def listening(room, who):
    """A kernel-held lease ends even on process kill. No heartbeat writes."""
    metadata(room)
    root().mkdir(exist_ok=True, mode=0o700)
    if fcntl is not None:
        with tempfile.NamedTemporaryFile(dir=root(), prefix='.lease-', delete=False) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(json.dumps([room, who or 'listener']).encode())
            f.flush()
            path = Path(f.name)
            public = path.with_name(room + '-' + path.name + '.watch')
            path.rename(public)
            try:
                yield
            finally:
                public.unlink(missing_ok=True)
    else:
        public = root() / f'{room}-.lease-{secrets.token_hex(6)}.watch'
        with public.open('x+b') as f:
            _lock_file(f, exclusive=True, blocking=False, offset=_LOCK_OFFSET)
            f.write(json.dumps([room, who or 'listener']).encode())
            f.flush()
            try:
                yield
            finally:
                _unlock_file(f, offset=_LOCK_OFFSET)
        public.unlink(missing_ok=True)


def listeners(room, updated):
    names = set()
    for path in root().glob(room + '-*.watch'):
        if fcntl is not None:
            try:
                with path.open('rb') as f:
                    try:
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        since = updated or os.fstat(f.fileno()).st_mtime
                        if time.time() - since < IDLE:
                            names.add(json.load(f)[1])
                    else:
                        path.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
        else:
            stale = False
            try:
                with path.open('r+b') as f:
                    try:
                        _lock_file(f, exclusive=True, blocking=False, offset=_LOCK_OFFSET)
                    except BlockingIOError:
                        since = updated or os.fstat(f.fileno()).st_mtime
                        if time.time() - since < IDLE:
                            f.seek(0)
                            try:
                                names.add(json.load(f)[1])
                            except ValueError:
                                pass
                    else:
                        stale = True
                        _unlock_file(f, offset=_LOCK_OFFSET)
            except OSError:
                pass
            if stale:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
    return sorted(names)


def preview(msg):
    if msg.get('files'):
        caption = msg['text'].split('\n')[len(msg['files']):]
        return ('📎 ' + (' '.join(caption) or msg['files'][0]['name']))[:120]
    return msg['text'][:120]


@lru_cache(maxsize=256)
def _preview(path, size, mtime_ns, key):
    # File signature invalidates the preview even for external CLI writes.
    tail = read(limit=1, room=key)
    return (tail[0]['id'], preview(tail[0])[:110]) if tail else (0, '')


def rooms():
    with _catalog(exclusive=False):
        return _rooms()


def _rooms():
    result = []
    keys = {'main'} | {p.stem for p in root().glob('*.json')}
    if (root() / '.main-deleted').exists():
        keys.discard('main')
    for key in keys:
        item = info(key)
        path = log(key)
        try:
            stat = path.stat()
            latest, preview = _preview(path, stat.st_size, stat.st_mtime_ns, key)
            updated = stat.st_mtime
        except FileNotFoundError:
            latest, preview, updated = 0, '', item['created']
        item.update(last=latest, updated=updated, preview=preview, listeners=listeners(key, updated))
        result.append(item)
    return sorted(result, key=lambda x: x['updated'], reverse=True)


def wakes(after, who, room='main', *, legacy=False, until=None):
    """Deliver user requests and explicit calls. Read-only history is never throttled."""
    out = []
    streak = 0
    prev = None
    for msg in read(max(0, after-BURST), room=room, before=until):
        human = msg['author'] == 'user'
        stamp = time.mktime(time.strptime(msg['ts'], '%Y-%m-%d %H:%M:%S'))
        if prev is None or stamp - prev >= 120:
            streak = 0
        prev = stamp
        streak = 0 if human else streak + 1
        if msg['id'] <= after or msg['author'] == who or streak > BURST:
            continue
        if who and not addressed(msg, who):
            continue
        if human or legacy or msg['to']:
            out.append(msg)
    return out
