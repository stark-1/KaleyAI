# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Garde-fou financier de Kaley.

Compteur tokens x prix en temps réel. Trois plafonds (tâche / jour / mois)
et trois seuils sur le mensuel : 50 % alerte, 80 % bascule modèle
économique, 100 % stop dur. Détecte les boucles (> N appels LLM en T min
sur la même tâche) et limite les itérations par tâche. Tout est tracé dans
``costs.md`` et dans la table ``costs``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

from kaley.config import Budget
from kaley.db import Database, now_iso


class Decision(str, Enum):
    OK = "ok"               # continue normalement
    ALERT = "alert"         # continue mais prévenir (50 %)
    ECONOMY = "economy"     # force le modèle économique (80 %)
    STOP_TASK = "stop_task"  # plafond tâche ou jour atteint
    STOP_ALL = "stop_all"   # plafond mensuel atteint -> stop dur


# Prix indicatifs OpenRouter, en USD par million de tokens (input, output).
# Mis à jour à la louche ; le coût réel renvoyé par l'API prime si dispo.
# Ordre = du plus spécifique au plus générique (price_for renvoie le 1er match).
PRICING: dict[str, tuple[float, float]] = {
    "glm": (0.93, 3.00),                # z-ai/glm-5.2 — modèle PAR DÉFAUT
    "claude-sonnet": (3.00, 15.00),     # modèle puissant (escalade)
    "claude-opus": (15.00, 75.00),
    "claude-haiku": (1.00, 5.00),
    "claude": (3.00, 15.00),
    "gemini-2.5-flash": (0.30, 2.50),   # vision / STT
    "gemini": (0.30, 2.50),
    "qwen3-235b": (0.15, 0.85),         # reflexion_approfondie
    "qwen": (0.15, 0.85),
    "mistral-small": (0.10, 0.30),
    "mistral-large": (2.00, 6.00),
    "llama-3.3-70b": (0.12, 0.30),
    "deepseek-chat": (0.28, 0.88),      # repli
    "deepseek": (0.28, 0.88),
}
_PRICING_FALLBACK = (3.00, 15.00)       # au pire, on surestime (prudent) plutôt que sous-estimer


def price_for(model: str) -> tuple[float, float]:
    m = model.lower()
    for key, prices in PRICING.items():
        if key in m:
            return prices
    return _PRICING_FALLBACK


def estimate_cost(model: str, prompt_tok: int, completion_tok: int) -> float:
    pin, pout = price_for(model)
    return (prompt_tok * pin + completion_tok * pout) / 1_000_000


@dataclass
class BudgetState:
    decision: Decision
    reason: str
    spent_task: float
    spent_day: float
    spent_month: float

    @property
    def blocked(self) -> bool:
        return self.decision in (Decision.STOP_TASK, Decision.STOP_ALL)

    @property
    def force_economy(self) -> bool:
        return self.decision == Decision.ECONOMY


def _day_start_iso() -> str:
    """Minuit LOCAL de Tille converti en UTC (revue 16/08 bis : minuit UTC =
    20 h ou 2 h du matin selon le fuseau → le plafond « jour » se réarmait en pleine soirée)."""
    from kaley import clock
    local = clock.now_local().replace(hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(timezone.utc).isoformat()


def _month_start_iso() -> str:
    from kaley import clock
    local = clock.now_local().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(timezone.utc).isoformat()


class BudgetGuard:
    def __init__(self, db: Database, budget: Budget):
        self.db = db
        self.b = budget
        self._alerted_50_month = ""  # mois (YYYY-MM) pour lequel l'alerte 50 % a été envoyée

    # --- agrégats ---
    def spent_today(self) -> float:
        return self.db.cost_since(_day_start_iso())

    def spent_month(self) -> float:
        return self.db.cost_since(_month_start_iso())

    def spent_task(self, task_id: int | None) -> float:
        if task_id is None:
            return 0.0
        row = self.db.query_one(
            "SELECT COALESCE(SUM(cost_usd),0) AS t FROM costs WHERE task_id=?",
            (task_id,),
        )
        return float(row["t"]) if row else 0.0

    # --- décision avant un appel LLM ---
    def check(self, task_id: int | None = None, urgent: bool = False) -> BudgetState:
        month = self.spent_month()
        day = self.spent_today()
        task = self.spent_task(task_id)

        def state(dec: Decision, reason: str) -> BudgetState:
            return BudgetState(dec, reason, task, day, month)

        # 100 % mensuel -> stop dur total.
        if month >= self.b.per_month * self.b.hard_stop:
            return state(Decision.STOP_ALL,
                         f"Plafond mensuel atteint ({month:.2f}/{self.b.per_month:.0f} $).")

        # Plafond tâche.
        if task >= self.b.per_task:
            return state(Decision.STOP_TASK,
                         f"Plafond tâche atteint ({task:.2f}/{self.b.per_task:.2f} $).")

        # Plafond jour : stop tout sauf urgent.
        if day >= self.b.per_day and not urgent:
            return state(Decision.STOP_TASK,
                         f"Plafond jour atteint ({day:.2f}/{self.b.per_day:.0f} $). Urgent seulement.")

        # 80 % mensuel -> modèle économique.
        if month >= self.b.per_month * self.b.economy_threshold:
            return state(Decision.ECONOMY,
                         f"80 % du budget mensuel — bascule modèle économique ({month:.2f} $).")

        # 50 % mensuel -> alerte (une fois PAR MOIS ; se réarme au changement de mois).
        this_month = datetime.now(timezone.utc).strftime("%Y-%m")
        if month >= self.b.per_month * self.b.alert_threshold and self._alerted_50_month != this_month:
            self._alerted_50_month = this_month
            return state(Decision.ALERT,
                         f"50 % du budget mensuel consommé ({month:.2f}/{self.b.per_month:.0f} $).")

        return state(Decision.OK, "")

    # --- détection de boucle ---
    def is_looping(self, task_id: int | None) -> bool:
        if task_id is None:
            return False
        window = (datetime.now(timezone.utc) - timedelta(seconds=self.b.loop_window_sec)).isoformat()
        calls = self.db.llm_calls_since(window, task_id=task_id)
        return calls > self.b.loop_max_calls

    def iterations_exceeded(self, current_iter: int) -> bool:
        return current_iter >= self.b.max_iterations_per_task

    # --- enregistrement après un appel LLM ---
    def record(
        self,
        model: str,
        prompt_tok: int,
        completion_tok: int,
        task_id: int | None = None,
        cache_hit: bool = False,
        cost_override: float | None = None,
    ) -> float:
        cost = 0.0 if cache_hit else (
            cost_override if cost_override is not None
            else estimate_cost(model, prompt_tok, completion_tok)
        )
        self.db.add_cost(model, prompt_tok, completion_tok, cost, task_id, cache_hit)
        if task_id is not None and cost:
            self.db.execute(
                "UPDATE tasks SET cost_usd = cost_usd + ?, updated_at=? WHERE id=?",
                (cost, now_iso(), task_id),
            )
        self.write_costs_md()
        return cost

    # --- rapport lisible ---
    def summary(self) -> dict[str, float]:
        return {
            "today": round(self.spent_today(), 4),
            "month": round(self.spent_month(), 4),
            "limit_day": self.b.per_day,
            "limit_month": self.b.per_month,
            "pct_month": round(100 * self.spent_month() / self.b.per_month, 1) if self.b.per_month else 0.0,
        }

    def write_costs_md(self) -> None:
        from kaley.config import config
        s = self.summary()
        lines = [
            "# Coûts Kaley",
            "",
            f"_Mis à jour : {now_iso()}_",
            "",
            f"- **Aujourd'hui** : {s['today']:.4f} $ / {s['limit_day']:.0f} $",
            f"- **Ce mois** : {s['month']:.4f} $ / {s['limit_month']:.0f} $  "
            f"({s['pct_month']:.1f} %)",
            "",
            "| Modèle | Appels | Tokens in | Tokens out | Coût $ |",
            "|---|---|---|---|---|",
        ]
        rows = self.db.query(
            "SELECT model, COUNT(*) n, SUM(prompt_tok) pin, SUM(completion_tok) pout, "
            "SUM(cost_usd) c FROM costs WHERE ts >= ? GROUP BY model ORDER BY c DESC",
            (_month_start_iso(),),
        )
        for r in rows:
            lines.append(
                f"| {r['model']} | {r['n']} | {r['pin'] or 0} | {r['pout'] or 0} | {(r['c'] or 0):.4f} |"
            )
        config.costs_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
