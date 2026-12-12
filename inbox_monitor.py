from os import walk
from pathlib import Path
from threading import Event
from time import monotonic


class InboxMonitor:
    def __init__(self, directory, *, recursive=False, excluded=()):
        self.directory = directory
        self.recursive = recursive
        self.excluded = set(excluded)
        self.stopped = Event()
        self.observed = {}
        self.processed = {}

    def stop(self):
        self.stopped.set()

    def paths(self):
        if not self.recursive:
            yield from self.directory.iterdir()
            return

        for folder, directories, files in walk(self.directory, onerror=self.handle_error):
            if self.stopped.is_set():
                return
            parent = Path(folder)
            directories[:] = [name for name in directories
                              if self.should_visit(parent / name)]
            yield from (parent / name for name in files)

    def should_visit(self, directory):
        return directory not in self.excluded and not directory.is_symlink() and not directory.is_junction()

    def handle_error(self, error):
        if error.filename and Path(error.filename) == self.directory:
            raise error

    def ready_files(self):
        paths = sorted((path for path in self.paths() if path.suffix.lower() == ".pdf"),
                       key=lambda path: str(path.relative_to(self.directory)).casefold())
        ready = []
        now = monotonic()
        previous = self.observed
        self.observed = {}
        for path in paths:
            if self.stopped.is_set():
                return []
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                info = path.stat()
            except OSError:
                continue
            signature = (info.st_size, info.st_mtime_ns)
            old_signature, since = previous.get(path, (None, now))
            if signature != old_signature:
                since = now
            self.observed[path] = signature, since
            if self.processed.get(path) == signature or now - since < 1.5 or not info.st_size:
                continue
            try:
                with path.open("rb") as stream:
                    stream.seek(max(0, info.st_size - 4096))
                    if b"%%EOF" in stream.read():
                        ready.append(path)
            except OSError:
                continue
        self.processed = {path: signature for path, signature in self.processed.items() if path in self.observed}
        return ready

    def mark_processed(self, path):
        self.processed[path] = self.observed[path][0]
