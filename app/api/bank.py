"""题库与题篮 Host API：给沙箱插件提供受控的数据通道。

插件不直接联网、不直接读库；舞台宿主（static/js/stage.js）把插件的
``bank.*`` / ``basket.*`` 请求转发到这些只读或带令牌的接口。

本文件只做 HTTP 形状与鉴权：题目读写一律经 ``app.core.bank_client`` 落到当前
活跃题库插件（v2 引擎）。插件不可用时如实回 503，不返回假数据。
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Callable

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response

from app.api import workspaces as workspace_api
from app.core import bank_provider, basket
from app.core import bank_client as bank
from app.core.question_store import QuestionValidationError, now_iso
from app.core.security import require_write_token
from jzo_plugin_sdk import transfer

router = APIRouter(tags=["bank"])


def _active() -> str:
    return bank_provider.resolve()["plugin_id"]


def _guard(call: Callable[[], Any], *, invalid: str = "题目不符合 Schema") -> Any:
    """领域异常 → HTTP：503 不可用、422 契约、409 冲突、404 找不到、400 其它。"""
    try:
        return call()
    except bank.BankUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "backend_unavailable", "message": str(exc)},
        ) from exc
    except QuestionValidationError as exc:
        raise HTTPException(
            status_code=422, detail={"message": invalid, "errors": exc.errors}
        ) from exc
    except bank.BankImportError as exc:
        summary = "；".join(
            f"第 {item['index']} 题" + (f"（{item['id']}）" if item.get("id") else "")
            + "：" + "；".join(item["errors"][:2])
            for item in exc.errors[:4]
        )
        raise HTTPException(
            status_code=422,
            detail={"message": f"{len(exc.errors)} 道题不符合 Schema，导入已整体回滚：{summary}",
                    "errors": exc.errors},
        ) from exc
    except bank.BankConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except bank.BankNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except bank.BankError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/bank/textbooks", summary="当前题库的教材版本清单（多版本大纲地基）")
def bank_textbooks() -> dict[str, Any]:
    """列活跃题库 provider 里登记的教材版本，并给出当前工作区实际生效的那一版。"""
    plugin_id = _active()
    items = _guard(lambda: bank.textbooks(plugin_id))
    active = workspace_api.active_textbook_id(plugin_id)
    return {"plugin_id": plugin_id, "items": items, "active_textbook_id": active}


@router.get("/api/bank/provider", summary="当前活跃的题库 provider（宿主与控制台都读它）")
def bank_provider_current() -> dict[str, Any]:
    """返回底座实际使用的题库插件；配置失效时回退默认并带 ``fallback_reason``。"""
    return bank_provider.resolve()


@router.get("/api/bank/provider/candidates", summary="可被选为题库的已装插件")
def bank_provider_candidates() -> dict[str, Any]:
    return {"active": _active(), "candidates": bank_provider.candidates()}


@router.post("/api/bank/provider", summary="切换活跃题库 provider",
             dependencies=[Depends(require_write_token)])
def bank_provider_set(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """用户亲手选的题库：必须已安装且声明 ``bank.provider``，否则 400。"""
    try:
        return bank_provider.set_provider(str(body.get("plugin_id") or ""))
    except bank_provider.ProviderRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/bank/dashboard/stats", summary="数据看板：四个数与最近录入（活跃题库，只读）")
def bank_dashboard_stats() -> dict[str, Any]:
    plugin_id = _active()
    return {"plugin_id": plugin_id, **_guard(lambda: bank.dashboard_stats(plugin_id))}


@router.get("/api/bank/dashboard/heatmap", summary="数据看板：过去 365 天按日入库热力图（活跃题库，只读）")
def bank_dashboard_heatmap(days: int = Query(365, ge=1, le=3650)) -> list[dict[str, Any]]:
    """返回裸数组 ``[{"date": "YYYY-MM-DD", "count": N}, ...]``，含今天、逐日补零。"""
    plugin_id = _active()
    return _guard(lambda: bank.daily_counts(plugin_id, days))


@router.get("/api/bank/plugins/{plugin_id}/stats", summary="题库统计（年级/难度/题型/章节）")
def bank_stats(plugin_id: str) -> dict[str, Any]:
    def load() -> dict[str, Any]:
        data = bank.stats(plugin_id)
        data["meta"] = bank.metadata(plugin_id)
        return data

    return _guard(load)


@router.get("/api/bank/plugins/{plugin_id}/questions", summary="按年级/难度/题型/考向/关键词分页取题")
def bank_questions(
    plugin_id: str,
    grade: str = Query("", max_length=32),
    difficulty: str = Query("", max_length=32),
    type: str = Query("", max_length=32),
    chapter: str = Query("", max_length=64),
    textbook: str = Query("", max_length=64),
    topic: str = Query("", max_length=20),
    q: str = Query("", max_length=100),
    page: int = Query(1, ge=1, le=10000),
    page_size: int = Query(20, ge=1, le=bank.MAX_PAGE_SIZE),
) -> dict[str, Any]:
    items, total = _guard(lambda: bank.list_questions(
        plugin_id,
        grade=grade,
        difficulty=difficulty,
        question_type=type,
        chapter=chapter,
        textbook=textbook,
        topic=topic,
        search=q,
        page=page,
        page_size=page_size,
    ))
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/api/bank/plugins/{plugin_id}/topics", summary="大纲树懒展开：不给 parent 取所选版本的册层")
def bank_topics(
    plugin_id: str,
    parent_id: str = Query("", max_length=20),
    q: str = Query("", max_length=100),
    textbook_id: str = Query("", max_length=32),
) -> dict[str, Any]:
    """返回一层节点，带子树题量与教研笔记条数，供左侧大纲树按 sort_order 懒展开。

    未显式给 ``textbook_id`` 时取当前工作区的教材版本偏好；偏好缺失或失效则用题库默认版本。
    """
    scope = textbook_id.strip()
    if not scope:
        try:
            scope = workspace_api.active_textbook_id(plugin_id)
        except bank.BankError:
            scope = ""
    items = _guard(lambda: bank.topics(
        plugin_id, parent_id=parent_id, search=q, textbook_id=scope
    ))
    return {"items": items, "total": len(items), "parent_id": parent_id, "textbook_id": scope}


@router.get(
    "/api/bank/plugins/{plugin_id}/topics/{topic_id}/notes",
    summary="考向节点的教研笔记（方法/易错点）",
)
def bank_topic_notes(plugin_id: str, topic_id: str) -> dict[str, Any]:
    return _guard(lambda: bank.topic_notes(plugin_id, topic_id))


@router.get("/api/bank/plugins/{plugin_id}/review", summary="待审队列：按灌库标记筛题并给分组计数")
def bank_review(
    plugin_id: str,
    flag: str = Query("", max_length=32),
    page: int = Query(1, ge=1, le=10000),
    page_size: int = Query(20, ge=1, le=bank.MAX_PAGE_SIZE),
) -> dict[str, Any]:
    def load() -> tuple[list[dict[str, Any]], int]:
        return bank.list_questions(
            plugin_id, flag=flag or "any", page=page, page_size=page_size
        )

    items, total = _guard(load)
    summary = _guard(lambda: bank.review_summary(plugin_id))
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "summary": summary,
    }


@router.patch(
    "/api/bank/plugins/{plugin_id}/questions/{question_id}",
    summary="按题回写可审字段并清除审核标记（人工审核页专用）",
    dependencies=[Depends(require_write_token)],
)
def bank_update_question(
    plugin_id: str, question_id: str, payload: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    """请求体形如 ``{"question": {...可审字段..., "clear_flags": [...]}}``。

    只接受题目内容与 ``clear_flags``；题目身份（``id`` / ``meta.created_at``）不在此
    通道里改。录题插件改题时可在同一请求里带 ``sources``，给了就整组重挂来源关系。
    """
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    patch = payload.get("question")
    if not isinstance(patch, dict):
        raise HTTPException(status_code=400, detail="缺少 question 对象")
    return _guard(
        lambda: bank.update_question(plugin_id, question_id, patch,
                                     sources=payload.get("sources")),
        invalid="修改后的题目不符合 Schema",
    )


@router.get("/api/bank/plugins/{plugin_id}/questions/{question_id}", summary="单题详情")
def bank_question(plugin_id: str, question_id: str) -> dict[str, Any]:
    return _guard(lambda: bank.get_question(plugin_id, question_id))


@router.get(
    "/api/bank/plugins/{plugin_id}/questions/{question_id}/sources",
    summary="一题挂的全部原卷（一题多卷，各自带原卷题号）",
)
def bank_question_sources(plugin_id: str, question_id: str) -> dict[str, Any]:
    return _guard(lambda: bank.question_sources(plugin_id, question_id))


@router.delete(
    "/api/bank/plugins/{plugin_id}/questions/{question_id}",
    summary="按题号删除一道题（录题插件删题经宿主写入）",
    dependencies=[Depends(require_write_token)],
)
def bank_delete_question(plugin_id: str, question_id: str) -> dict[str, Any]:
    """删题只删题目本身；共享的来源/学校/大纲节点保留。

    删成功后把该题从题篮一并摘掉——否则组卷页会留一条指向已删题目的死引用。
    题篮摘除失败不影响删除结果（题篮是易失的展示态集合，不是事实来源）。
    """
    result = _guard(lambda: bank.delete_question(plugin_id, question_id))
    try:
        basket.remove(question_id)
    except basket.BasketError:
        pass
    return result


@router.post(
    "/api/bank/plugins/{plugin_id}/questions",
    status_code=201,
    summary="新增一道题（录题插件经宿主写入）",
    dependencies=[Depends(require_write_token)],
)
def bank_create_question(plugin_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """请求体形如 ``{"question": {...标准结构...}, "sources": [...]}``；ID 由底座签发。"""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    question = payload.get("question")
    if not isinstance(question, dict):
        raise HTTPException(status_code=400, detail="缺少 question 对象")
    return _guard(lambda: bank.create_question(
        plugin_id, question, sources=payload.get("sources")
    ))


@router.get("/api/bank/export", summary="导出当前工作区题库为标准 .json（可再导入回来）")
def bank_export() -> Response:
    """把当前工作区题库打包成交换包，直接落盘成 ``.json``。"""
    plugin_id = _active()
    documents = _guard(lambda: bank.export_documents(plugin_id))
    bundle = transfer.build_bundle(plugin_id, documents, now_iso())
    filename = f"jiuzhang-bank-{plugin_id}-{now_iso()[:10].replace('-', '')}.json"
    return JSONResponse(
        content=bundle,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/api/bank/import",
    summary="批量导入 .json / .zip 题目包（宿主校验后批量写入）",
    dependencies=[Depends(require_write_token)],
)
def bank_import(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """请求体形如 ``{"filename": "pack.json", "content_base64": "..."}``。

    包可以是单个题目对象、题目数组，或带 ``questions`` 的交换包；``.zip`` 里每个
    ``.json`` 成员都按同一口径解析。任一题不合格即整批回滚并逐题报错。
    """
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    filename = str(payload.get("filename") or "").strip()[:160]
    content = payload.get("content_base64")
    if not isinstance(content, str) or not content.strip():
        raise HTTPException(status_code=400, detail="缺少 content_base64")
    mode = str(payload.get("mode") or "upsert")
    if mode not in ("upsert", "skip"):
        raise HTTPException(status_code=400, detail="mode 只能是 upsert 或 skip")
    try:
        raw = base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="题目包不是合法的 base64") from exc
    try:
        documents = transfer.parse_bundle(raw, filename)
    except transfer.TransferError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    plugin_id = _active()
    report = _guard(lambda: bank.import_questions(plugin_id, documents, mode=mode))
    return {"plugin_id": plugin_id, **report}


@router.get("/api/bank/plugins/{plugin_id}/random", summary="按筛选条件随机取一题")
def bank_random(
    plugin_id: str,
    grade: str = Query("", max_length=32),
    difficulty: str = Query("", max_length=32),
    type: str = Query("", max_length=32),
    chapter: str = Query("", max_length=64),
    textbook: str = Query("", max_length=64),
    topic: str = Query("", max_length=20),
    q: str = Query("", max_length=100),
) -> dict[str, Any]:
    question = _guard(lambda: bank.random_question(
        plugin_id,
        grade=grade,
        difficulty=difficulty,
        question_type=type,
        chapter=chapter,
        textbook=textbook,
        topic=topic,
        search=q,
    ))
    if question is None:
        raise HTTPException(status_code=404, detail="当前筛选条件下没有题目")
    return question


@router.get("/api/basket", summary="读题篮；expand=true 时附带题目全文")
def read_basket(expand: bool = Query(False)) -> dict[str, Any]:
    items = basket.list_items()
    if not expand:
        return {"items": items, "total": len(items)}
    grouped: dict[str, list[str]] = {}
    for item in items:
        grouped.setdefault(item["plugin_id"], []).append(item["question_id"])
    documents: dict[str, dict[str, Any]] = {}
    for plugin_id, ids in grouped.items():
        try:
            for document in bank.get_many(plugin_id, ids):
                documents[document["id"]] = document
        except bank.BankError:
            # 插件被卸载或题库缺失：题篮保留 ID，但本次不回全文，不把整篮判死
            continue
    enriched = [
        {**item, "question": documents[item["question_id"]]}
        for item in items if item["question_id"] in documents
    ]
    return {"items": enriched, "total": len(enriched), "missing": len(items) - len(enriched)}


@router.post(
    "/api/basket",
    summary="向题篮加题（批量）；默认追加，mode=replace 时整体替换",
    dependencies=[Depends(require_write_token)],
)
def write_basket(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    plugin_id = payload.get("plugin_id")
    ids = payload.get("ids")
    if isinstance(payload.get("id"), str):
        ids = [payload["id"]]
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="ids 必须是非空数组")
    if len(ids) > basket.MAX_BASKET:
        raise HTTPException(status_code=400, detail=f"一次最多加 {basket.MAX_BASKET} 题")
    if not isinstance(plugin_id, str):
        raise HTTPException(status_code=400, detail="缺少 plugin_id")

    found = _guard(lambda: bank.get_many(plugin_id, ids))
    if len(found) != len({item for item in ids if isinstance(item, str)}):
        raise HTTPException(status_code=400, detail="有题目不在该题库中，题篮未写入")

    mode = str(payload.get("mode") or "append")
    try:
        if mode == "replace":
            items = basket.replace(
                [{"question_id": item["id"], "plugin_id": plugin_id} for item in found]
            )
        else:
            items = basket.add(plugin_id, [item["id"] for item in found])
    except basket.BasketError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"items": items, "total": len(items)}


@router.delete(
    "/api/basket/{question_id}",
    summary="从题篮移除一题",
    dependencies=[Depends(require_write_token)],
)
def delete_basket_item(question_id: str) -> dict[str, Any]:
    try:
        items = basket.remove(question_id)
    except basket.BasketError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"items": items, "total": len(items)}


@router.delete(
    "/api/basket",
    summary="清空题篮",
    dependencies=[Depends(require_write_token)],
)
def clear_basket() -> dict[str, Any]:
    return {"items": basket.clear(), "total": 0}
