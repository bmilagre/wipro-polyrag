"""Human-readable ingestion progress on stderr; stdout is reserved for JSON."""
import sys
import time

from tqdm import tqdm


class IngestProgress:
    def __init__(self, *, enabled=True, stream=None, clock=time.monotonic):
        self.enabled = enabled
        self.stream = stream if stream is not None else sys.stderr
        self.clock = clock
        self.bar = None
        self.last_refresh = 0.0
        self.detail = ""
        self.counts = {"inserted": 0, "unchanged": 0}

    def message(self, text):
        if self.enabled:
            tqdm.write(text, file=self.stream)
            self.stream.flush()

    def validation(self, documents):
        self.message("Import: Dokumente vorab pruefen und zaehlen ...")
        count = 0
        with tqdm(desc="Pruefung", unit="Dok", file=self.stream, ascii=True,
                  dynamic_ncols=True, mininterval=1, disable=not self.enabled) as bar:
            for _ in documents:
                count += 1
                bar.update(1)
        return count

    def start(self, total):
        if total <= 0:
            raise ValueError("Import progress requires a non-empty corpus.")
        self.bar = tqdm(total=total, desc="Import", unit="Dok", file=self.stream,
                        ascii=True, dynamic_ncols=True, mininterval=1,
                        disable=not self.enabled)

    def status(self, text):
        self.detail = " ".join(str(text).split())
        if self.bar is None:
            self.message(self.detail)
            return
        self._refresh(force=self.stream.isatty() and self.detail.startswith("Embedding Batch"))

    def _refresh(self, *, force=False):
        if self.bar is None:
            return
        self.bar.set_postfix_str(
            f"neu={self.counts['inserted']}, vorhanden={self.counts['unchanged']}; {self.detail}",
            refresh=False,
        )
        now = self.clock()
        if force or now - self.last_refresh >= 1:
            self.bar.refresh()
            self.last_refresh = now

    def advance(self, result):
        # Called only after Store.ingest has committed or verified an existing document.
        if result not in self.counts:
            raise ValueError(f"Unknown import result: {result}")
        self.counts[result] += 1
        self.detail = "Dokument gespeichert" if result == "inserted" else "Dokument bereits vorhanden"
        self._refresh()
        self.bar.update(1)

    def close(self):
        if self.bar is not None:
            self._refresh(force=True)
            self.bar.close()
            self.bar = None
