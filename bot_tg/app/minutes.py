"""Common facts and document order for the two forms of minutes."""

import json
import re

from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
BLANK = "________________"


class Decision(BaseModel):
    action: Text
    timestamp: Text
    assignment: bool
    owner: str = ""
    deadline: str = ""
    deliverable: str = ""


class Topic(BaseModel):
    title: Text
    speaker: str = ""
    heard: Text
    discussion: list[Text]
    decisions: list[Decision]
    unresolved: list[Text]


class Minutes(BaseModel):
    title: Text
    organization: str = ""
    date: str = ""
    place: str = ""
    number: str = ""
    chair: str = ""
    secretary: str = ""
    attendees: list[Text]
    absent: str = ""
    topics: list[Topic] = Field(min_length=1)

    @classmethod
    def from_response(cls, raw, transcript):
        raw = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw.strip(), flags=re.I)
        minutes = cls.model_validate_json(raw)
        starts = set(re.findall(r"^\[(\d+:\d\d:\d\d)–", transcript, flags=re.M))
        for topic in minutes.topics:
            for decision in topic.decisions:
                if decision.timestamp not in starts:
                    raise ValueError("Decision references an unknown transcript segment")
        return minutes

    def blocks(self, brief=False):
        yield "center", self.organization or f"Организация: {BLANK}"
        yield "title", "ПРОТОКОЛ"
        yield "center", self.title
        yield "metadata", f"{self.date or BLANK}     № {self.number or '________'}"
        yield "center", self.place or f"Место проведения: {BLANK}"
        yield "body", f"Председатель — {self.chair or BLANK}"
        yield "body", f"Секретарь — {self.secretary or BLANK}"
        long_list = len(self.attendees) > 10
        present = "; ".join(self.attendees) or BLANK
        if long_list:
            present = f"{len(self.attendees)} человек (список в приложении 1)."
        yield "body", f"Присутствовали: {present}"
        if self.absent:
            yield "body", f"Отсутствовали: {self.absent}"
        yield "heading", "ПОВЕСТКА ДНЯ"
        for i, topic in enumerate(self.topics, 1):
            yield "body", f"{i}. {topic.title}"
        for i, topic in enumerate(self.topics, 1):
            yield "heading", f"{i}. {topic.title}"
            yield "label", "СЛУШАЛИ"
            speaker = topic.speaker or "Докладчик не указан"
            yield "body", speaker if brief else f"{speaker}. {topic.heard}"
            if not brief:
                yield "label", "ВЫСТУПИЛИ"
                for speech in topic.discussion or ["Дополнительные выступления в записи не выделены."]:
                    yield "body", speech
            yield "label", "РЕШИЛИ"
            if not topic.decisions:
                yield "body", "В записи решение не зафиксировано."
            for j, item in enumerate(topic.decisions, 1):
                line = f"{i}.{j}. {item.action.rstrip('.')}."
                if item.assignment:
                    line += f" Ответственный: {item.owner or 'не назначен'}. Срок: {item.deadline or 'не указан'}."
                    if item.deliverable:
                        line += f" Результат: {item.deliverable}."
                yield "body", f"{line} [{item.timestamp}]"
            if topic.unresolved:
                yield "label", "Открытые вопросы"
                for question in topic.unresolved:
                    yield "body", question
        yield "signature", f"Председатель     ______________     {self.chair or BLANK}"
        yield "signature", f"Секретарь            ______________     {self.secretary or BLANK}"
        if long_list:
            yield "heading", "Приложение 1. Список присутствовавших"
            for i, person in enumerate(self.attendees, 1):
                yield "body", f"{i}. {person}"

    def preview(self):
        lines = [self.title]
        for i, topic in enumerate(self.topics, 1):
            lines.append(f"\n{i}. {topic.title}")
            for item in topic.decisions:
                details = " · ".join(filter(None, (item.owner, item.deadline)))
                lines.append(f"{item.action} {details} [{item.timestamp}]".replace("  [", " ["))
            if not topic.decisions:
                lines.append("Решение не зафиксировано.")
        return "\n".join(lines)


SCHEMA = json.dumps(Minutes.model_json_schema(), ensure_ascii=False)
