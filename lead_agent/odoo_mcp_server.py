from typing import Literal

from mcp.server.fastmcp import FastMCP

import lead_stats

mcp = FastMCP("odoo-crm")


@mcp.tool()
def lead_overview(date_from: str | None = None, date_to: str | None = None) -> dict:
    """Get a headline summary of CRM leads.

    Args:
        date_from: Start date (YYYY-MM-DD), inclusive, on lead creation date. Omit for no lower bound.
        date_to: End date (YYYY-MM-DD), inclusive, on lead creation date. Omit for no upper bound.

    Returns:
        dict with:
            total: number of leads created in the period.
            open: leads still in progress (not won, not lost).
            won: leads in a won stage.
            lost: leads marked lost (archived).
            win_rate_pct: won / (won + lost) * 100, rounded to 1 decimal; null if nothing closed.
    """
    return lead_stats.lead_overview(date_from, date_to)


Dimension = Literal[tuple(lead_stats.DIMENSION)]


@mcp.tool()
def leads_by(dimension: Dimension, date_from: str | None = None, # type: ignore
             date_to: str | None = None, top: int = 15, group: str | None = None) -> dict:
    """Break down CRM leads by one dimension, with data ready for a chart.

    Args:
        dimension: What to group by. stage, salesperson, team, source, medium, campaign,
            country, lost_reason, tag, or time buckets month, quarter, year (by creation date).
            With tag, a lead with several tags is counted once per tag.
        date_from: Start date (YYYY-MM-DD), inclusive, on lead creation date. Omit for no lower bound.
        date_to: End date (YYYY-MM-DD), inclusive, on lead creation date. Omit for no upper bound.
        top: For non-time dimensions, how many groups to return, largest first. Not a filter:
            keep the default and use group to get one specific group.
        group: Return only the group with this name (case-insensitive), e.g. "Referral"
            for dimension source. Omit to get all groups.

    Returns:
        dict with:
            dimension: the dimension used.
            rows: list of groups, each with group (name), total, open, won, lost,
                win_rate_pct (won / (won + lost) * 100, null if nothing closed),
                won_revenue (sum of expected revenue of won leads).
                Time dimensions are in time order; others sorted by total, descending.
            chart: {type: "line" | "bar", title, labels, datasets: [{label, data}]},
                one label per row, datasets "Total leads" and "Won".
    """
    return lead_stats.leads_by(dimension, date_from, date_to, top, group)


@mcp.tool()
def win_probability(lead_name: str | None = None, top: int = 10) -> dict:
    """Predict which open leads will be won soon, using the trained GNN model.

    Args:
        lead_name: Name (or part of it) of one lead to score. Omit to rank all open leads.
        top: When lead_name is omitted, how many of the most likely leads to return.

    Returns:
        dict. For one lead: name, create_date, at (scoring time), horizon_days and
            win_probability (0-1, chance to be won within horizon_days).
            Without lead_name: open_leads (count) and top (list of those dicts, most likely first).
            On failure: error, and candidates when the name matched several leads or none.
    """
    return lead_stats.win_probability(lead_name, top)


@mcp.tool()
def suggest_salesperson(lead_name: str | None = None, lead_id: int | None = None, top: int = 10) -> dict:
    """Suggest which salesperson should take a lead ("nên giao lead này cho ai", "gợi ý sale").
    Only suggests: it never assigns the lead to anyone.

    Args:
        lead_name: Name (or part of it) of one open lead. Omit to get all open leads without a salesperson.
        lead_id: Id of one lead, from candidates, when several leads share a name.
        top: When no lead is given, how many leads to list.

    Returns:
        dict with matching_leads (count) and suggestions: list of {lead_id, lead, team, current_salesperson,
            suggested_salesperson, top_3}. top_3 is best first: chance to win if that person takes the lead,
            industry fit (see industry_fit_meaning) and open leads they hold.
            The order also counts workload, so the first is not always the highest chance.
            On failure: error, and candidates when the name matched several leads.
    """
    return lead_stats.suggest_salesperson(lead_name, lead_id, top)


@mcp.tool()
def ml_model(action: Literal["info", "train", "train_status"] = "info") -> dict:
    """Manage the win-probability model (MLOps): see the live model, retrain it, or check a retrain.

    Only use "train" when the user explicitly asks to retrain; it takes several minutes.

    Args:
        action: "info" for the production model, "train" to start a retrain in the background,
            "train_status" for the state of the last retrain.

    Returns:
        dict. info: model (name and version), leads, latest (newest lead date) and metrics
            (test_auc: AUC on the held-out test period; baseline_priority_auc: AUC of ranking by the
            manual priority field; best_val_auc: AUC on the validation period, used to pick the epoch).
            train / train_status: status (idle = no retrain since the service started, running,
            done, failed), started, finished;
            when done, version_before, version_now, new_test_auc (the model just trained) and
            production_test_auc (the live model); if version_now == version_before the new model
            was not better and was not promoted. When failed, log.
            On failure: error.
    """
    return lead_stats.ml_model(action)


if __name__ == "__main__":
    mcp.run()