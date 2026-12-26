from __future__ import annotations

from superagent.core.model import latest_report


def preview(text: str) -> str:
    return " ".join(text.split())[:160]


def ticket_card(ticket: dict) -> dict:
    ended = ticket.get("ended")
    state = ended.get("outcome") if ended else "working"
    return {
        "ticket_id": ticket["id"],
        "title": ticket.get("title", ""),
        "state": state,
        "preview": preview((latest_report(ticket) or {}).get("summary", "")),
        "read": f"ticket/{ticket['id']}",
    }


def text_page(resource: str, text: str, offset: int, limit: int) -> dict:
    end = min(len(text), offset + limit)
    return {
        "resource": resource,
        "offset": offset,
        "total_chars": len(text),
        "next_offset": end if end < len(text) else None,
        "text": text[offset:end],
    }


def related_tickets(tickets: list[dict]) -> dict:
    def sort_key(ticket: dict) -> tuple:
        return (0 if ticket.get("ended") is None else 1, ticket.get("createdAt", ""))

    order = sorted(tickets, key=sort_key, reverse=True)
    return {
        "related_tickets": [ticket_card(ticket) for ticket in order[:8]],
        "tickets_total": len(tickets),
    }