"""Normalize report prose while preserving all evidence anchors."""
import json
import re

from pydantic import BaseModel

from app.agents.model import AnalysisModel
from app.schemas.analysis import AnalysisReportPayload

SCALARS = ("summary", "information_sufficiency", "reply_draft")
LISTS = ("possible_causes", "recommended_actions", "uncertainties", "follow_up_questions")
ZH = re.compile(r"[\u3400-\u9fff]")


class Translations(BaseModel):
    translations: list[str]


async def chinese_report(report: AnalysisReportPayload, model: AnalysisModel) -> AnalysisReportPayload:
    values = {field: getattr(report, field) for field in SCALARS + LISTS}
    slots = {}
    for field, value in values.items():
        if isinstance(value, list):
            slots.update({f"{field}.{i}": text for i, text in enumerate(value) if not ZH.search(text)})
        elif not ZH.search(value):
            slots[field] = value
    if not slots:
        return report
    raw = await model.generate(
        system_prompt=(
            "你是技术译者。按输入顺序把每个字符串翻译为简体中文。保留代码、库名、"
            "异常名称、链接和数字，保持含义和不确定性。输出 JSON 对象 {\"translations\":"
            " [String, ...]}。数组长度必须等于输入长度。"
        ),
        user_prompt=json.dumps(list(slots.values()), ensure_ascii=False),
    )
    translations = Translations.model_validate_json(raw).translations
    if len(translations) != len(slots) or any(not ZH.search(text) for text in translations):
        raise ValueError("报告中文化未完成")
    translated = dict(zip(slots, translations, strict=True))
    data = report.model_dump()
    for key, text in translated.items():
        field, _, index = key.partition(".")
        if index:
            data[field][int(index)] = text
        else:
            data[field] = text
    return AnalysisReportPayload.model_validate(data)
