"""Deterministic analytics derived from a seeker's normalized tracker cards."""

from collections import Counter
from datetime import date, datetime, timedelta

from application_tracker import PIPELINE_STATUSES


DATE_FILTERS = {"7": 7, "30": 30, "90": 90, "all": None}


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def _month_start(value):
    return value.replace(day=1)


def _next_month(value):
    if value.month == 12:
        return value.replace(year=value.year + 1, month=1, day=1)
    return value.replace(month=value.month + 1, day=1)


def _historical_metrics(cards, events):
    grouped = {}
    for event in events or []:
        key = (event.get("application_type"), event.get("application_id") if event.get("application_type") == "internal" else event.get("tracker_id"))
        grouped.setdefault(key, []).append(event)

    tracked = []
    for card in cards:
        key = ("external" if card.get("is_external") else "internal", card.get("id"))
        app_events = sorted(grouped.get(key, []), key=lambda event: event.get("changed_at") or datetime.min)
        initial = next((event for event in app_events if event.get("previous_status") is None), None)
        if initial:
            tracked.append((initial, [event for event in app_events if event is not initial and event.get("previous_status") is not None]))

    tracked_count = len(tracked)
    if not tracked_count:
        return {
            "available": False, "tracked_applications": 0, "coverage_percent": 0,
            "response_rate": None, "interview_conversion_rate": None,
            "offer_conversion_rate": None, "time_to_first_response_days": None,
            "time_to_first_interview_days": None, "time_to_first_offer_days": None,
        }

    response_statuses = {"Under Review", "Interview", "Offer", "Rejected"}
    response_count = interview_count = offer_count = 0
    response_days, interview_days, offer_days = [], [], []
    for initial, transitions in tracked:
        start = initial.get("changed_at")
        def first_elapsed(target_statuses):
            matching = [event.get("changed_at") for event in transitions
                        if event.get("new_status") in target_statuses and event.get("changed_at") and start]
            if not matching:
                return None
            return max(0, (min(matching) - start).total_seconds() / 86400)

        response_time = first_elapsed(response_statuses)
        interview_time = first_elapsed({"Interview"})
        offer_time = first_elapsed({"Offer"})
        response_count += response_time is not None
        interview_count += interview_time is not None
        offer_count += offer_time is not None
        if response_time is not None:
            response_days.append(response_time)
        if interview_time is not None:
            interview_days.append(interview_time)
        if offer_time is not None:
            offer_days.append(offer_time)

    average = lambda values: round(sum(values) / len(values), 1) if values else None
    total = len(cards)
    return {
        "available": True,
        "tracked_applications": tracked_count,
        "coverage_percent": round(100 * tracked_count / total) if total else 0,
        "response_rate": round(100 * response_count / tracked_count),
        "interview_conversion_rate": round(100 * interview_count / tracked_count),
        "offer_conversion_rate": round(100 * offer_count / tracked_count),
        "time_to_first_response_days": average(response_days),
        "time_to_first_interview_days": average(interview_days),
        "time_to_first_offer_days": average(offer_days),
    }


def build_application_analytics(cards, period="30", today=None, history_events=None):
    """Return metrics, chart series and plain-language insights for one period."""
    today = today or date.today()
    period = period if period in DATE_FILTERS else "30"
    days = DATE_FILTERS[period]
    cutoff = today - timedelta(days=days - 1) if days else None
    filtered = [
        dict(card) for card in cards
        if (applied := _as_date(card.get("applied_date"))) is not None
        and (cutoff is None or applied >= cutoff)
    ]

    total = len(filtered)
    counts = Counter(card.get("status") for card in filtered)
    status_counts = {status: counts.get(status, 0) for status in PIPELINE_STATUSES}
    responded = sum(status_counts[status] for status in ("Under Review", "Interview", "Offer", "Rejected"))
    interview_count = status_counts["Interview"]
    offer_count = status_counts["Offer"]
    rejection_count = status_counts["Rejected"]
    percent = lambda numerator, denominator: round(100 * numerator / denominator) if denominator else 0

    # Daily buckets are useful for a week, weekly for shorter ranges, and monthly for all-time.
    bucket_kind = "day" if period == "7" else "week" if period in {"30", "90"} else "month"
    activity = Counter()
    for card in filtered:
        applied = _as_date(card["applied_date"])
        if bucket_kind == "day":
            key = applied
        elif bucket_kind == "week":
            key = applied - timedelta(days=applied.weekday())
        else:
            key = _month_start(applied)
        activity[key] += 1

    if bucket_kind == "day":
        bucket_keys = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
        labels = [key.strftime("%a") for key in bucket_keys]
    elif bucket_kind == "week":
        start = cutoff - timedelta(days=cutoff.weekday()) if cutoff else today - timedelta(days=89)
        end = today - timedelta(days=today.weekday())
        bucket_keys = []
        key = start
        while key <= end:
            bucket_keys.append(key)
            key += timedelta(days=7)
        labels = [key.strftime("%b %d") for key in bucket_keys]
    else:
        starts = [_month_start(_as_date(card["applied_date"])) for card in filtered]
        key = min(starts) if starts else _month_start(today)
        last = _month_start(today)
        bucket_keys = []
        while key <= last:
            bucket_keys.append(key)
            key = _next_month(key)
        labels = [key.strftime("%b %y") for key in bucket_keys]

    activity_values = [activity.get(key, 0) for key in bucket_keys]
    maximum = max(activity_values, default=0)
    activity_chart = [
        {"label": label, "count": count, "height": round(100 * count / maximum) if maximum else 0}
        for label, count in zip(labels, activity_values)
    ]
    status_chart = [
        {"label": status, "count": status_counts[status],
         "width": percent(status_counts[status], total)}
        for status in PIPELINE_STATUSES
    ]
    pipeline_chart = [
        {"label": "Applied", "count": total, "width": 100 if total else 0},
        {"label": "Responded", "count": responded, "width": percent(responded, total)},
        {"label": "Interview", "count": interview_count, "width": percent(interview_count, total)},
        {"label": "Offer", "count": offer_count, "width": percent(offer_count, total)},
    ]

    role_counts = Counter(str(card.get("job_title") or "Unspecified role").strip() for card in filtered)
    company_counts = Counter(str(card.get("company_name") or "Unspecified company").strip() for card in filtered)
    most_roles = role_counts.most_common(5)
    most_companies = company_counts.most_common(5)
    followups = [card for card in filtered if card.get("follow_up_due")]
    upcoming_interviews = [card for card in filtered if card.get("interview_upcoming")]

    insights = []
    if total < 3:
        insights.append("Your application volume is low for this period. Consider broadening your search criteria or saving a search alert for roles that fit your skills.")
    if most_roles:
        role, count = most_roles[0]
        insights.append(f"Your most applied role is {role} ({count} application{'s' if count != 1 else ''}).")
    if most_companies:
        company, count = most_companies[0]
        insights.append(f"You applied most often to {company} ({count} application{'s' if count != 1 else ''}).")
    if len(activity_values) >= 2:
        recent, previous = sum(activity_values[-2:]), sum(activity_values[-4:-2]) if len(activity_values) >= 4 else activity_values[0]
        if recent > previous:
            insights.append("Application activity increased in the latest chart period.")
        elif recent < previous:
            insights.append("Application activity slowed in the latest chart period.")
        else:
            insights.append("Application activity was steady across the latest chart periods.")
    stalled = status_counts["Under Review"]
    if stalled:
        insights.append(f"{stalled} application{'s are' if stalled != 1 else ' is'} currently under review; use the tracker to note follow-up dates and outcomes.")
    if followups:
        insights.append(f"{len(followups)} application{'s are' if len(followups) != 1 else ' is'} marked for follow-up based on the tracker’s seven-day reminder rule.")
    if upcoming_interviews:
        insights.append(f"You have {len(upcoming_interviews)} upcoming interview{'s' if len(upcoming_interviews) != 1 else ''} recorded in the tracker.")
    if not insights:
        insights.append("Add applications to your tracker to see role trends, pipeline movement, and follow-up opportunities here.")

    return {
        "period": period,
        "cards": filtered,
        "total": total,
        "status_counts": status_counts,
        "interviews": interview_count,
        "offers": offer_count,
        "rejections": rejection_count,
        "response_rate": percent(responded, total),
        "interview_conversion_rate": percent(interview_count, total),
        "offer_conversion_rate": percent(offer_count, total),
        "responded": responded,
        "status_chart": status_chart,
        "activity_chart": activity_chart,
        "activity_bucket": bucket_kind,
        "pipeline_chart": pipeline_chart,
        "most_roles": most_roles,
        "most_companies": most_companies,
        "followups": followups,
        "upcoming_interviews": upcoming_interviews,
        "insights": insights,
        "history": _historical_metrics(filtered, history_events),
    }
