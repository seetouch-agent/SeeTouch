"""Carry the titles actually observed in Bilibili result cards across app switches."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .observation import Observation


_FIRST_VIDEO = re.compile(r"(?:搜索结果[里中的]*|[把将])\s*第\s*[一1]\s*[条个部]\s*(?:独立)?视频(?:的)?(?:完整)?标题")
_SAVE_SINGLE_NOTE = re.compile(
    r"\s*(?:保存|记录|写入|记)(?:到|在|入)?\s*(?:Notally\s*(?:的|里|中)?\s*)?"
    r"(?:一[条篇个]|一个)?(?:新的?|新建的)?笔记(?:软件)?[里中内]?\s*[。.!！]?\s*$", re.IGNORECASE)
_ROLES = {"video": "独立视频", "nested": "账号卡内嵌视频", "live": "直播"}
_QUOTED_QUERY = re.compile(r"搜索\s*[‘“「『\"']([^’”」』\"']+)[’”」』\"']")

def requests_video_note(instruction: str) -> bool:
    match = _FIRST_VIDEO.search(instruction)
    return match is not None and bool(_SAVE_SINGLE_NOTE.match(instruction, match.end()))

def matches_search(observation: Observation, instruction: str) -> bool:
    query = _QUOTED_QUERY.search(instruction)
    if not query:
        return False
    return any(n.text == query[1] and not n.password
               and (n.editable or "search" in n.resource.lower() or "keyword" in n.resource.lower())
               for n in observation.nodes)


def verified_detail(observation: Observation) -> str:
    titles = {n.result_title for n in observation.nodes if n.result_role == "detail"
              and n.result_title and not n.password}
    return titles.pop() if len(titles) == 1 else ""


@dataclass(frozen=True)
class VideoResults:
    cards: tuple[tuple[str, str], ...]
    first: str = ""

    @classmethod
    def observe(cls, observation: Observation) -> VideoResults | None:
        titles = sorted((n for n in observation.nodes if not n.password
                         and n.result_role in _ROLES and n.result_title),
                        key=lambda n: (n.bounds[1], n.bounds[0]))
        if not titles:
            return None
        video = next((n for n in titles if n.result_role == "video"), None)
        first = video.result_title if video is not None and video.result_list_start else ""
        return cls(tuple((n.result_role, n.result_title) for n in titles[:12]), first)

    @classmethod
    def restore(cls, event: dict) -> VideoResults | None:
        rows = event.get("cards")
        if not isinstance(rows, list):
            return None
        cards = tuple((row[0], row[1]) for row in rows[:12]
                      if isinstance(row, (tuple, list)) and len(row) == 2
                      and isinstance(row[0], str) and row[0] in _ROLES and isinstance(row[1], str) and row[1])
        first = event.get("first")
        return cls(cards, first if ("video", first) in cards else "") if cards else None

    def describe(self) -> str:
        cards = [{"类型": _ROLES[role], "标题": title} for role, title in self.cards[:8]]
        first = self.first or next((t for r, t in self.cards if r == "video"), "")
        facts = {"当前可见结果": cards}
        if first:
            label = "列表顶部首个可识别的独立视频" if self.first else "当前可见首个可识别的独立视频"
            facts[label] = first
        return "按搜索结果所属卡片读取的界面数据（标题均为原文）：\n" + json.dumps(facts, ensure_ascii=False)

    def conflicts_with_copy(self, instruction: str, text: str, *, verified_title: str | None = None) -> bool:
        expected = self.first if verified_title is None else verified_title
        return bool(self.first and text != expected and requests_video_note(instruction))
