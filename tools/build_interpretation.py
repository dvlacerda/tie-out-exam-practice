"""Build data/interpretation.json: data-interpretation (regression) exams fitted on the
restaurant case data (Excel part 4). Each exam uses one menu item, or all items together,
and has five questions that mirror the case: prediction 7 days ahead, a continuous
coefficient (temperature), a dummy coefficient (game day), a quadratic term and an
interaction (sales one year ago × game day). All numbers are real OLS fits.

Usage: python tools/build_interpretation.py
"""
import json
import os

import numpy as np
import pandas as pd
from scipy import stats

ROOT = os.path.join(os.path.dirname(__file__), "..")
X = os.path.join(ROOT, "datasets", "Restaurant_regression_data.xlsm")

sales = pd.read_excel(X, "salesData")
weather = pd.read_excel(X, "weatherData")
games = pd.read_excel(X, "gameData")


def ols(y, cols, names):
    Xm = np.column_stack([np.ones(len(y))] + cols)
    beta, *_ = np.linalg.lstsq(Xm, y, rcond=None)
    resid = y - Xm @ beta
    n, k = Xm.shape
    s2 = resid @ resid / (n - k)
    se = np.sqrt(np.diag(s2 * np.linalg.inv(Xm.T @ Xm)))
    t = beta / se
    p = 2 * stats.t.sf(np.abs(t), n - k)
    r2 = 1 - (resid @ resid) / ((y - y.mean()) @ (y - y.mean()))
    return {
        "rows": [{"term": nm, "b": float(b), "se": float(s), "t": float(tt), "p": float(pp)}
                 for nm, b, s, tt, pp in zip(["Intercept"] + names, beta, se, t, p)],
        "n": int(n), "r2": float(r2), "adjr2": float(1 - (1 - r2) * (n - 1) / (n - k)),
        "sey": float(np.sqrt(s2)),
    }


def r(v, d=2):
    return round(float(v), d)


def fp(p):
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def sig(p):
    return ("statistically significant at the 5% level" if p < 0.05
            else "not statistically significant at the 5% level")


def money(v):
    return f"${abs(v):,.2f}"


def build(label, df):
    df = df.merge(weather, on="date", how="left").merge(games[["date", "gameDay"]], on="date", how="left")
    df["gameDay"] = df.gameDay.fillna(0).astype(int)
    df = df.dropna(subset=["netTotal", "netTotal_7", "netTotal_364", "tmax"]).sort_values("date")
    y = df.netTotal.to_numpy(float)
    ng = int(df.gameDay.sum())
    item = "total daily sales" if label == "All menu items" else f"daily sales of {label}"
    qs = []

    # 1 prediction 7 days ahead
    m = ols(y, [df.netTotal_7.to_numpy(float), df.netTotal_364.to_numpy(float), df.gameDay.to_numpy(float)],
            ["Sales 7 days earlier", "Sales 364 days earlier", "Game day"])
    last = df.iloc[-1]
    target = last.date + pd.Timedelta(days=7)
    lag364_date = target - pd.Timedelta(days=364)
    hit = df[df.date == lag364_date]
    lag364 = float(hit.netTotal.iloc[0]) if len(hit) else float(last.netTotal_364)
    lag7 = float(last.netTotal)
    b = [r(x["b"], 3) for x in m["rows"]]
    pred = b[0] + b[1] * lag7 + b[2] * lag364 + b[3] * 0
    qs.append({
        "type": "prediction", "model": m,
        "equation": "Predicted sales = b₀ + b₁·[Sales 7 days earlier] + b₂·[Sales 364 days earlier] + b₃·[Game day]",
        "prompt": f"Bob wants a forecast of {item} on {target:%A %d %B %Y}, 7 days after the last day in the data. "
                  f"That day is not a game day. Sales on {last.date:%d %B %Y} (7 days earlier) were {money(lag7)} and "
                  f"sales on {lag364_date:%d %B %Y} (364 days earlier) were {money(lag364)}. Predict sales and say "
                  f"how confident you are.",
        "check": {"label": "Predicted sales", "value": round(pred, 2), "tol": max(1.0, abs(pred) * 0.005), "unit": "$"},
        "answer": [
            f"Prediction: {b[0]} + {b[1]} × {lag7:g} + {b[2]} × {lag364:g} + {b[3]} × 0 = {money(pred)}.",
            f"Confidence: the model explains R² = {m['r2']:.2f} of the day-to-day variation, and the standard error "
            f"of the regression is {money(m['sey'])}. A rough 95% range is the prediction ± 2 × {m['sey']:.2f}, i.e. "
            f"{money(pred - 2 * m['sey'])} to {money(pred + 2 * m['sey'])}"
            + (", so the forecast is only a rough guide." if m["r2"] < 0.5 else "."),
            "The prediction only uses information Bob has today: last week’s sales, sales on the same weekday last "
            "year, and the game schedule.",
        ],
        "checklist": ["Plugged in the given values, including Game day = 0", "Stated the predicted dollar amount",
                      "Used R² and/or the standard error to judge confidence"],
    })

    # 2 continuous: temperature
    m = ols(y, [df.tmax.to_numpy(float)], ["Max temperature (°F)"])
    b0, b1 = m["rows"][0], m["rows"][1]
    qs.append({
        "type": "continuous", "model": m, "equation": "Predicted sales = a₀ + a₁·[Max temperature]",
        "prompt": f"Bob asks whether {item} are affected by temperature. Interpret the coefficient on maximum temperature.",
        "answer": [
            f"Each 1 °F increase in the day’s maximum temperature is associated with predicted {item} that are "
            f"{money(b1['b'])} {'higher' if b1['b'] > 0 else 'lower'}.",
            f"The p-value is {fp(b1['p'])}, so the coefficient is {sig(b1['p'])}"
            + (": the data are consistent with no linear association." if b1["p"] >= 0.05 else "."),
            f"R² = {m['r2']:.3f}: temperature alone explains {m['r2'] * 100:.1f}% of the variation in sales. This is an "
            f"association; it does not by itself show that temperature causes the change.",
        ],
        "checklist": ["Gave direction and size per 1 °F, in dollars", "Used the p-value against 5%",
                      "Did not claim causality"],
    })

    # 3 dummy: game day
    m = ols(y, [df.gameDay.to_numpy(float)], ["Game day"])
    b0, b1 = m["rows"][0], m["rows"][1]
    qs.append({
        "type": "dummy", "model": m, "equation": "Predicted sales = a₀ + a₁·[Game day]",
        "prompt": f"Does a game day affect {item}? Interpret the coefficient on Game day (1 = university football game "
                  f"that day, 0 = no game).",
        "answer": [
            f"The intercept ({money(b0['b'])}) is predicted {item} on a day without a game, the reference group.",
            f"On game days predicted sales are {money(b1['b'])} {'higher' if b1['b'] > 0 else 'lower'} than on days "
            f"without a game, i.e. {money(b0['b'] + b1['b'])}.",
            f"p = {fp(b1['p'])}, so the difference is {sig(b1['p'])}. Only {ng} of {m['n']} days are game days, so "
            f"the estimate is imprecise (standard error {money(b1['se'])}).",
        ],
        "checklist": ["Named the reference group (no game)", "Gave the difference in dollars",
                      "Judged significance and noted the few game days"],
    })

    # 4 quadratic temperature
    t = df.tmax.to_numpy(float)
    m = ols(y, [t, t ** 2], ["Max temperature", "Max temperature²"])
    b2 = m["rows"][2]
    turn = -m["rows"][1]["b"] / (2 * b2["b"])
    in_range = df.tmax.min() < turn < df.tmax.max()
    qs.append({
        "type": "quadratic", "model": m,
        "equation": "Predicted sales = c₀ + c₁·[Max temperature] + c₂·[Max temperature]²",
        "prompt": "What do you learn from the p-value of the squared temperature term?",
        "answer": [
            f"The squared term has p = {fp(b2['p'])}, so it is {sig(b2['p'])}.",
            ("This is evidence that the relationship between temperature and sales is curved rather than a straight line"
             + (f"; the {'peak' if b2['b'] < 0 else 'low point'} is at about {turn:.0f} °F, inside the observed range "
                f"({df.tmax.min():.0f}–{df.tmax.max():.0f} °F)." if in_range else ".")) if b2["p"] < 0.05 else
            "There is no clear evidence of curvature: a straight-line temperature effect is an adequate description.",
            f"The sign of c₂ ({b2['b']:.4f}) says the curve is {'concave (∩)' if b2['b'] < 0 else 'convex (∪)'}; the "
            "individual coefficients c₁ and c₂ should not be interpreted separately.",
        ],
        "checklist": ["Compared the squared-term p-value with 5%", "Concluded about (non)linearity",
                      "Did not interpret c₁ on its own"],
    })

    # 5 interaction: sales a year ago × game day
    l = df.netTotal_364.to_numpy(float)
    g = df.gameDay.to_numpy(float)
    m = ols(y, [l, g, l * g], ["Sales 364 days earlier", "Game day", "Sales 364 days earlier × Game day"])
    d0, d1, d2, d3 = [x["b"] for x in m["rows"]]
    p3 = m["rows"][3]["p"]
    qs.append({
        "type": "interaction", "model": m,
        "equation": "Predicted sales = d₀ + d₁·[Sales 364 days earlier] + d₂·[Game day] + d₃·([Sales 364 days earlier]×[Game day])",
        "prompt": "Explain how sales one year ago interact with a game day to explain current sales. Interpret all coefficients.",
        "answer": [
            f"Intercept ({d0:.2f}): predicted sales on a non-game day when sales a year earlier were $0 (outside the data, "
            "so only a reference point).",
            f"Sales 364 days earlier ({d1:.3f}): on non-game days, each extra $1 of sales a year ago goes with "
            f"{money(d1)} {'higher' if d1 > 0 else 'lower'} predicted sales today.",
            f"Game day ({d2:.2f}): the game-day difference when last year’s sales were $0; with an interaction this gap "
            "changes with last year’s sales.",
            f"Interaction ({d3:.3f}, p = {fp(p3)}): on game days the slope on last year’s sales is {d1:.3f} + ({d3:.3f}) = "
            f"{d1 + d3:.3f}. The interaction is {sig(p3)}"
            + (", so game days change how strongly last year predicts this year." if p3 < 0.05 else
               f", so there is no clear evidence that the relationship differs on game days (only {ng} game days)."),
            f"Group equations: no game: {d0:.2f} + {d1:.3f}·Sales₋₃₆₄; game day: {d0 + d2:.2f} + {d1 + d3:.3f}·Sales₋₃₆₄.",
        ],
        "checklist": ["Interpreted all four coefficients", "Combined d₁ + d₃ into the game-day slope",
                      "Judged the interaction’s p-value"],
    })
    return {"title": label, "n": int(len(df)), "gameDays": ng, "questions": qs}


exams = []
agg = sales.groupby("date")[["netTotal", "netTotal_7", "netTotal_364"]].sum().reset_index()
exams.append(build("All menu items", agg))
for item in sorted(sales.LineItem.unique()):
    exams.append(build(item, sales[sales.LineItem == item][["date", "netTotal", "netTotal_7", "netTotal_364"]]))
for i, e in enumerate(exams, 1):
    e["id"] = f"R{i:02d}"
    for j, q in enumerate(e["questions"], 1):
        q["id"] = f"R{i:02d}-{j}"

with open(os.path.join(ROOT, "data", "interpretation.json"), "w", encoding="utf-8") as fh:
    json.dump({"source": "Restaurant_regression_data.xlsm", "exams": exams}, fh, ensure_ascii=False)
print(len(exams), "exams")
for e in exams[:3]:
    print(e["title"], e["n"], e["gameDays"])
    for q in e["questions"]:
        print("  ", q["type"], [(x["term"], round(x["b"], 3), round(x["p"], 3)) for x in q["model"]["rows"]], round(q["model"]["r2"], 3))
    print("  ", e["questions"][0]["answer"][0])
