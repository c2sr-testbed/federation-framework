# plot.py
import os
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.colors as pc
from plotly.subplots import make_subplots
from pathlib import Path

def _norm(val, vmin, vmax):
    if vmax is None or vmin is None or vmax == vmin:
        return 0.5
    return max(0.0, min(1.0, (val - vmin) / (vmax - vmin)))

def _color_for(val, vmin, vmax, scale="Turbo"):
    return pc.sample_colorscale(scale, _norm(val, vmin, vmax))[0]

def stacked_metrics_plot_df(
    df: pd.DataFrame,
    round_num: int | None = None,
    out_dir: str = "plots",
    base_name: str = "metrics",
    metrics_label: str | None = "system",
    title: str | None = None,
    include_png: bool = False,  # requires kaleido if True
) -> str:
    """
    Build a stacked Plotly HTML figure from a DataFrame and save it next to the CSV.
    Returns: output HTML path.
    """
    os.makedirs(out_dir, exist_ok=True)

    # Sort & normalize columns
    if "global_step" in df.columns:
        df = df.sort_values("global_step").reset_index(drop=True)
    else:
        df = df.reset_index(drop=True)
        df["global_step"] = np.arange(len(df))

    if "segment_kind" not in df.columns:
        df["segment_kind"] = "epoch"  # default if missing

    # Derived columns
    df["dram_used_gb"] = (
        df["mem_used_bytes"] / (1024**3) if "mem_used_bytes" in df.columns else np.nan
    )
    df["vram_used_gb"] = (
        df["gpu_mem_used_bytes"] / (1024**3) if "gpu_mem_used_bytes" in df.columns else np.nan
    )

    # GPU util%: prefer tegrastats, else fallback to mem util * 100
    if "gpu_util_pct" not in df.columns or df["gpu_util_pct"].isna().all():
        if "gpu_mem_util" in df.columns:
            df["gpu_util_pct"] = pd.to_numeric(df["gpu_mem_util"], errors="coerce") * 100.0
        else:
            df["gpu_util_pct"] = np.nan

    # Continuous epoch color: epoch value for in-epoch rows; segment_id+0.4 for "between"
    epoch_num = pd.to_numeric(df.get("epoch", np.nan), errors="coerce")
    segid = pd.to_numeric(df.get("segment_id", np.nan), errors="coerce")
    df["epoch_for_color"] = np.where(~epoch_num.isna(), epoch_num, segid + 0.4)

    # Which metrics are available
    metrics = []
    for col, name in [
        ("cpu_cores_used", "CPU cores used"),
        ("gpu_util_pct",   "GPU util (%)"),
        ("dram_used_gb",   "DRAM used (GiB)"),
        ("vram_used_gb",   "VRAM used (GiB)"),
    ]:
        if col in df.columns and not df.dropna(subset=[col]).empty:
            metrics.append((col, name))
    if not metrics:
        raise ValueError("No available metrics to plot.")

    # Title
    if title is None:
        prefix = []
        if round_num is not None:
            prefix.append(f"Round {round_num}")
        if metrics_label:
            prefix.append(str(metrics_label))
        prefix_txt = " – ".join(prefix) if prefix else "System"
        title = f"{prefix_txt}: CPU / GPU% / DRAM / VRAM vs Global Step (stacked; color = epoch, dashed = between)"

    fig = make_subplots(
        rows=len(metrics), cols=1, shared_xaxes=True,
        vertical_spacing=0.04,
        subplot_titles=[name for _, name in metrics],
    )

    def add_metric_row(ycol: str, row_idx: int):
        d = df.dropna(subset=[ycol]).copy()
        if d.empty:
            return
        vmin, vmax = d["epoch_for_color"].min(), d["epoch_for_color"].max()
        for seg_kind, dash in (("epoch", None), ("between", "dash")):
            dd = d[d["segment_kind"] == seg_kind]
            if dd.empty:
                continue
            for val, g in dd.groupby("epoch_for_color", sort=True):
                color = _color_for(val, vmin, vmax)
                epoch_label = g["epoch"].iloc[0] if "epoch" in g.columns else np.nan
                if pd.isna(epoch_label):
                    sid = int(g["segment_id"].iloc[0]) if "segment_id" in g.columns and not pd.isna(g["segment_id"].iloc[0]) else -1
                    series_name = f"between (E{sid}→E{sid+1})"
                else:
                    series_name = f"E{int(epoch_label)}"

                fig.add_trace(
                    go.Scatter(
                        x=g["global_step"],
                        y=g[ycol],
                        mode="lines+markers",
                        line=dict(width=2, dash=dash, color=color),
                        marker=dict(size=4, color=color),
                        name=series_name,
                        legendgroup=str(val),
                        showlegend=False,
                        text=[seg_kind] * len(g),
                        customdata=np.stack([
                            g.get("epoch", pd.Series([-1]*len(g))).fillna(-1),
                            g.get("epoch_step", pd.Series([-1]*len(g))).fillna(-1),
                            g.get("gpu_util_pct", pd.Series([np.nan]*len(g))).fillna(np.nan),
                            g.get("dram_used_gb", pd.Series([np.nan]*len(g))).fillna(np.nan),
                            g.get("vram_used_gb", pd.Series([np.nan]*len(g))).fillna(np.nan),
                        ], axis=1),
                        hovertemplate="<br>".join([
                            "step=%{x}",
                            f"{ycol}=%{{y:.4g}}",
                            "segment=%{text}",
                            "epoch=%{customdata[0]:.0f}",
                            "epoch_step=%{customdata[1]:.0f}",
                            "GPU %=%{customdata[2]:.0f}",
                            "DRAM GiB=%{customdata[3]:.2f}",
                            "VRAM GiB=%{customdata[4]:.2f}",
                            "<extra></extra>",
                        ])
                    ),
                    row=row_idx, col=1
                )
        fig.update_yaxes(title_text=ycol, row=row_idx, col=1)

    for i, (col, _) in enumerate(metrics, start=1):
        add_metric_row(col, i)

    fig.update_layout(
        title=title,
        template="plotly_white",
        height=280 * len(metrics),
        hovermode="x unified",
    )
    fig.update_xaxes(title_text="Global step", row=len(metrics), col=1)

    out_html = os.path.join(out_dir, f"{base_name}.html")
    # Inline JS so MLflow can display it offline
    fig.write_html(out_html, include_plotlyjs=True)

    if include_png:
        try:
            import plotly.io as pio  # requires kaleido installed
            out_png = os.path.join(out_dir, f"{base_name}.png")
            pio.write_image(fig, out_png, scale=2, width=1200, height=max(400, 280*len(metrics)))
        except Exception:
            pass  # PNG is optional

    return out_html

def stacked_metrics_plot_csv(
    csv_name: str,
    round_num: int | None = None,
    out_dir: str = "plots",
    metrics_label: str | None = "system",
    include_png: bool = False,
) -> str:
    """
    Read <csv_name>.csv (if no suffix provided), plot, and save <out_dir>/<csv_name>.html.
    Returns: output HTML path.
    """
    p = Path(csv_name)
    if p.suffix.lower() != ".csv":
        p = p.with_suffix(".csv")
    df = pd.read_csv(p)
    return stacked_metrics_plot_df(
        df,
        round_num=round_num,
        out_dir=out_dir,
        base_name=p.stem,
        metrics_label=metrics_label,
        include_png=include_png,
    )
