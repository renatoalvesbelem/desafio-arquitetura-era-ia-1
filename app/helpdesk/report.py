import json
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import HTTPException

from .ports import LanguageModel, ModelUnavailable, ReportJobs, TicketSource
from .schemas import PeriodInput, Topic, TopicsReport

PARALLEL_BATCHES = 4


class TopicsReporter:
    def __init__(self, model: LanguageModel, tickets: TicketSource, jobs: ReportJobs, tickets_per_call: int):
        self._model = model
        self._tickets = tickets
        self._jobs = jobs
        self._tickets_per_call = tickets_per_call

    def check(self, period: PeriodInput) -> None:
        if period.start > period.end:
            raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")

    def run(self, job_id: str, period: PeriodInput) -> None:
        try:
            report = self._report(job_id, period)
        except ModelUnavailable:
            self._jobs.fail(job_id, "O modelo não respondeu; tente gerar o relatório novamente")
        except Exception:
            self._jobs.fail(job_id, "Falha inesperada ao gerar o relatório")
        else:
            self._jobs.finish(job_id, report)

    def _report(self, job_id: str, period: PeriodInput) -> TopicsReport:
        selected = self._tickets.in_period(period.start, period.end)
        total = len(selected)
        self._jobs.progress(job_id, 0, total)

        # O mês inteiro não cabe numa chamada: processa em lotes, alguns ao mesmo tempo.
        batches = [selected[first:first + self._tickets_per_call]
                   for first in range(0, total, self._tickets_per_call)]
        pool = ThreadPoolExecutor(max_workers=PARALLEL_BATCHES)
        try:
            futures = [pool.submit(self._topics_of, batch) for batch in batches]
            sizes = {future: len(batch) for future, batch in zip(futures, batches)}
            done = 0
            for future in as_completed(futures):
                future.result()
                done += sizes[future]
                self._jobs.progress(job_id, done, total)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        # A agregação segue a ordem original dos lotes para os exemplos saírem como no processamento sequencial.
        totals: dict[str, dict] = {}
        for future in futures:
            for item in future.result():
                current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
                current["count"] += item["count"]
                current["examples"] = (current["examples"] + item["examples"])[:3]

        items = [Topic(topic=name, **data) for name, data in totals.items()]
        items.sort(key=lambda t: (-t.count, t.topic))
        return TopicsReport(start=period.start, end=period.end, total_tickets=total, topics=items)

    def _topics_of(self, batch: list[dict]) -> list[dict]:
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        return json.loads(self._model.complete(f"TASK: topics\n{content}"))["topics"]
