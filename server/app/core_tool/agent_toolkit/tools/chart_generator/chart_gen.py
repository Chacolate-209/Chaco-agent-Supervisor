import json
import os
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Tuple

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase


PREFERRED_CJK_FONT_NAMES: Tuple[str, ...] = (
    "Microsoft YaHei",
    "Microsoft JhengHei",
    "SimHei",
    "PingFang SC",
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "WenQuanYi Zen Hei",
    "Arial Unicode MS",
    "FangSong",
    "KaiTi",
    "STSong",
    "STFangsong",
    "STKaiti",
)

PREFERRED_WINDOWS_FONT_FILES: Tuple[str, ...] = (
    "msyh.ttc",
    "msyhbd.ttc",
    "msyhl.ttc",
    "msjh.ttc",
    "msjhbd.ttc",
    "msjhl.ttc",
    "simhei.ttf",
    "simsun.ttc",
    "simkai.ttf",
    "Deng.ttf",
    "Dengb.ttf",
    "Dengl.ttf",
)


def _ensure_namespace(data: Any) -> Any:
    if isinstance(data, dict):
        return SimpleNamespace(**{k: _ensure_namespace(v) for k, v in data.items()})
    return data


@lru_cache(maxsize=1)
def _resolve_preferred_font_names() -> List[str]:
    import matplotlib
    from matplotlib import font_manager

    resolved: List[str] = []
    seen: set[str] = set()
    available_names = {
        str(item.name).strip()
        for item in font_manager.fontManager.ttflist
        if str(getattr(item, "name", "")).strip()
    }

    for font_name in PREFERRED_CJK_FONT_NAMES:
        if font_name in available_names and font_name not in seen:
            resolved.append(font_name)
            seen.add(font_name)

    if os.name == "nt":
        fonts_root = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for file_name in PREFERRED_WINDOWS_FONT_FILES:
            font_path = fonts_root / file_name
            if not font_path.exists():
                continue
            try:
                font_manager.fontManager.addfont(str(font_path))
                font_name = str(font_manager.FontProperties(fname=str(font_path)).get_name() or "").strip()
            except Exception:
                continue
            if font_name and font_name not in seen:
                resolved.append(font_name)
                seen.add(font_name)

    return resolved


def _configure_matplotlib_fonts(matplotlib_module: Any) -> None:
    preferred_names = _resolve_preferred_font_names()
    current_sans = list(matplotlib_module.rcParams.get("font.sans-serif", []) or [])
    merged: List[str] = []
    seen: set[str] = set()
    for font_name in preferred_names + current_sans:
        name = str(font_name or "").strip()
        if not name or name in seen:
            continue
        merged.append(name)
        seen.add(name)

    if merged:
        matplotlib_module.rcParams["font.family"] = ["sans-serif"]
        matplotlib_module.rcParams["font.sans-serif"] = merged
    matplotlib_module.rcParams["axes.unicode_minus"] = False


def _load_matplotlib_pyplot():
    import matplotlib

    matplotlib.use("Agg")
    _configure_matplotlib_fonts(matplotlib)
    import matplotlib.pyplot as plt

    return plt


def _to_float_list(values: Iterable[Any], *, field: str) -> List[float]:
    out: List[float] = []
    for idx, value in enumerate(values):
        try:
            out.append(float(value))
        except Exception as exc:
            raise ValueError(f"{field}[{idx}] is not numeric: {value}") from exc
    return out


def _normalize_payload(
    data: Any,
    *,
    default_series_name: str = "Series 1",
) -> Tuple[List[str], List[Dict[str, Any]]]:
    if isinstance(data, str):
        text = data.strip()
        if not text:
            raise ValueError("data is empty")
        try:
            data = json.loads(text)
        except Exception as exc:
            raise ValueError("data string must be valid JSON") from exc

    if isinstance(data, dict):
        if (
            "labels" in data
            and isinstance(data.get("labels"), list)
            and isinstance(data.get("values"), list)
        ):
            labels = [str(item) for item in data["labels"]]
            values = _to_float_list(data["values"], field="values")
            if len(labels) != len(values):
                raise ValueError("labels length must match values length")
            return labels, [{"name": str(data.get("series_name") or default_series_name), "values": values}]

        if "labels" in data and isinstance(data.get("labels"), list) and isinstance(data.get("series"), list):
            labels = [str(item) for item in data["labels"]]
            series_out: List[Dict[str, Any]] = []
            for idx, item in enumerate(data["series"]):
                if not isinstance(item, dict):
                    raise ValueError(f"series[{idx}] must be an object")
                values = _to_float_list(item.get("values") or [], field=f"series[{idx}].values")
                if len(values) != len(labels):
                    raise ValueError(f"series[{idx}] length must match labels length")
                series_out.append(
                    {
                        "name": str(item.get("name") or f"Series {idx + 1}"),
                        "values": values,
                    }
                )
            if not series_out:
                raise ValueError("series is empty")
            return labels, series_out

        if "items" in data and isinstance(data.get("items"), list):
            items = data["items"]
            labels: List[str] = []
            values_raw: List[Any] = []
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    raise ValueError(f"items[{idx}] must be an object")
                if "label" not in item or "value" not in item:
                    raise ValueError(f"items[{idx}] requires label/value")
                labels.append(str(item.get("label")))
                values_raw.append(item.get("value"))
            values = _to_float_list(values_raw, field="items.value")
            return labels, [{"name": str(data.get("series_name") or default_series_name), "values": values}]

        if all(not isinstance(v, (dict, list, tuple, set)) for v in data.values()):
            labels = [str(k) for k in data.keys()]
            values = _to_float_list(data.values(), field="mapping values")
            return labels, [{"name": default_series_name, "values": values}]

        raise ValueError(
            "Unsupported data object format. Supported: {labels+values}, {labels+series}, {items}, or mapping."
        )

    if isinstance(data, list):
        if not data:
            raise ValueError("data list is empty")

        if all(isinstance(item, dict) for item in data):
            labels: List[str] = []
            values_raw: List[Any] = []
            for idx, item in enumerate(data):
                if "label" in item and "value" in item:
                    labels.append(str(item.get("label")))
                    values_raw.append(item.get("value"))
                    continue
                if "x" in item and "y" in item:
                    labels.append(str(item.get("x")))
                    values_raw.append(item.get("y"))
                    continue
                raise ValueError(f"data[{idx}] requires label/value or x/y")
            values = _to_float_list(values_raw, field="list values")
            return labels, [{"name": default_series_name, "values": values}]

        values = _to_float_list(data, field="data")
        labels = [str(i + 1) for i in range(len(values))]
        return labels, [{"name": default_series_name, "values": values}]

    raise ValueError("Unsupported data type. Expected object, list, or JSON string.")


class ChartGenerator(ToolBase):
    SERVER_NAME = "chart_generator"
    _FORMAT_ALLOWLIST = {"png", "svg", "pdf"}

    def __init__(self, config: Any):
        super().__init__(config)
        self.chart_dir = os.path.join(self.output_dir, "charts")
        self.chart_cfg = self._get_chart_config()

    def _get_chart_config(self) -> Any:
        tools_cfg = getattr(self.config, "tools", None)
        chart_cfg = getattr(tools_cfg, "chart_generator", None) if tools_cfg else None
        if chart_cfg is None:
            chart_cfg = getattr(self.config, "chart_generator", None)
        if chart_cfg is None:
            chart_cfg = SimpleNamespace(default_format="png", dpi=150, width=10, height=6)
            if tools_cfg is None:
                setattr(self.config, "tools", SimpleNamespace())
                tools_cfg = getattr(self.config, "tools")
            setattr(tools_cfg, "chart_generator", chart_cfg)
            setattr(self.config, "chart_generator", chart_cfg)
        chart_cfg = _ensure_namespace(chart_cfg)
        setattr(getattr(self.config, "tools"), "chart_generator", chart_cfg)
        setattr(self.config, "chart_generator", chart_cfg)
        return chart_cfg

    async def connect(self) -> None:
        return None

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {
            self.SERVER_NAME: [
                Tool(
                    tool_name="generate_chart",
                    server_name=self.SERVER_NAME,
                    description=(
                        "根据已准备好的结构化数据生成图表（bar/line/pie），返回图片路径。"
                        "优先用于：数据可视化、报告配图。不要用于清洗原始数据或撰写图表说明；"
                        "如果任务还要求说明文件，先生成图，再用写文件工具输出说明。"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "chart_type": {
                                "type": "string",
                                "enum": ["bar", "line", "pie"],
                                "description": "Chart type.",
                            },
                            "data": {
                                "description": (
                                    "Chart data. Supports: "
                                    "{labels:[...],values:[...]}, "
                                    "{labels:[...],series:[{name,values}]}, "
                                    "{items:[{label,value}]}, "
                                    "{\"A\":10,\"B\":20}, or JSON string of these formats."
                                ),
                            },
                            "title": {"type": "string", "description": "Optional chart title."},
                            "x_label": {"type": "string", "description": "Optional x-axis label."},
                            "y_label": {"type": "string", "description": "Optional y-axis label."},
                            "series_name": {
                                "type": "string",
                                "description": "Default series name when input has a single value list.",
                            },
                            "output_name": {
                                "type": "string",
                                "description": "Optional output file name. Extension decides format when present.",
                            },
                            "output_format": {
                                "type": "string",
                                "enum": ["png", "svg", "pdf"],
                                "description": "Output format when output_name has no extension.",
                            },
                            "width": {"type": "number", "description": "Figure width in inches."},
                            "height": {"type": "number", "description": "Figure height in inches."},
                            "dpi": {"type": "integer", "description": "Output DPI."},
                            "legend": {
                                "type": "boolean",
                                "description": "Whether to show legend for multi-series line/bar chart.",
                            },
                        },
                        "required": ["chart_type", "data"],
                        "additionalProperties": True,
                    },
                )
            ]
        }

    def _resolve_output_path(self, *, output_name: Optional[str], output_format: Optional[str]) -> Path:
        Path(self.chart_dir).mkdir(parents=True, exist_ok=True)
        default_fmt = str(getattr(self.chart_cfg, "default_format", "png") or "png").strip().lower()
        fmt = str(output_format or default_fmt).strip().lower()
        if fmt not in self._FORMAT_ALLOWLIST:
            fmt = "png"

        base_name = ""
        if output_name:
            candidate = Path(str(output_name).strip()).name
            if candidate:
                suffix = Path(candidate).suffix.lower().lstrip(".")
                if suffix in self._FORMAT_ALLOWLIST:
                    fmt = suffix
                    candidate = Path(candidate).stem
                base_name = candidate
        if not base_name:
            base_name = f"chart_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"

        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", base_name).strip("._")
        if not safe_name:
            safe_name = "chart"

        path = Path(self.chart_dir) / f"{safe_name}.{fmt}"
        if not path.exists():
            return path

        idx = 1
        while True:
            candidate = Path(self.chart_dir) / f"{safe_name}_{idx}.{fmt}"
            if not candidate.exists():
                return candidate
            idx += 1

    @staticmethod
    def _draw_bar(ax: Any, labels: List[str], series: List[Dict[str, Any]]) -> None:
        if len(series) == 1:
            ax.bar(labels, series[0]["values"], label=series[0]["name"])
            return

        base = list(range(len(labels)))
        width = 0.8 / len(series)
        for idx, item in enumerate(series):
            offset = (idx - (len(series) - 1) / 2.0) * width
            positions = [x + offset for x in base]
            ax.bar(positions, item["values"], width=width, label=item["name"])
        ax.set_xticks(base)
        ax.set_xticklabels(labels)

    @staticmethod
    def _draw_line(ax: Any, labels: List[str], series: List[Dict[str, Any]]) -> None:
        for item in series:
            ax.plot(labels, item["values"], marker="o", linewidth=1.8, label=item["name"])

    @staticmethod
    def _draw_pie(ax: Any, labels: List[str], series: List[Dict[str, Any]]) -> str:
        values = series[0]["values"]
        ax.pie(values, labels=labels, autopct="%1.1f%%", startangle=90)
        ax.axis("equal")
        if len(series) > 1:
            return "pie chart uses the first series only"
        return ""

    async def generate_chart(
        self,
        chart_type: str,
        data: Any,
        title: Optional[str] = None,
        x_label: Optional[str] = None,
        y_label: Optional[str] = None,
        series_name: Optional[str] = None,
        output_name: Optional[str] = None,
        output_format: Optional[str] = None,
        width: Optional[float] = None,
        height: Optional[float] = None,
        dpi: Optional[int] = None,
        legend: bool = True,
        **_: Any,
    ) -> str:
        chart_kind = str(chart_type or "").strip().lower()
        if chart_kind not in {"bar", "line", "pie"}:
            return f"Unsupported chart_type: {chart_type}. Use bar/line/pie."

        labels, series = _normalize_payload(
            data,
            default_series_name=str(series_name or "Series 1"),
        )
        if not labels:
            return "Chart data is empty."
        for idx, item in enumerate(series):
            if len(item["values"]) != len(labels):
                return f"Series length mismatch at index {idx}."

        fig_width = float(width or getattr(self.chart_cfg, "width", 10) or 10)
        fig_height = float(height or getattr(self.chart_cfg, "height", 6) or 6)
        fig_dpi = int(dpi or getattr(self.chart_cfg, "dpi", 150) or 150)
        output_path = self._resolve_output_path(output_name=output_name, output_format=output_format)

        plt = _load_matplotlib_pyplot()
        note = ""
        fig, ax = plt.subplots(figsize=(fig_width, fig_height), dpi=fig_dpi)
        try:
            if chart_kind == "bar":
                self._draw_bar(ax, labels, series)
            elif chart_kind == "line":
                self._draw_line(ax, labels, series)
            else:
                note = self._draw_pie(ax, labels, series)

            if title:
                ax.set_title(str(title))
            if chart_kind in {"bar", "line"}:
                if x_label:
                    ax.set_xlabel(str(x_label))
                if y_label:
                    ax.set_ylabel(str(y_label))
                if legend and len(series) > 1:
                    ax.legend()
                ax.grid(axis="y", linestyle="--", alpha=0.3)

            fig.tight_layout()
            fig.savefig(output_path)
        finally:
            plt.close(fig)

        payload = {
            "status": "ok",
            "chart_type": chart_kind,
            "labels_count": len(labels),
            "series_count": len(series),
            "output_path": str(output_path),
            "note": note,
        }
        return json.dumps(payload, ensure_ascii=False)

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name != "generate_chart":
            return f"Unknown chart_generator tool: {tool_name}"
        try:
            return await self.generate_chart(**(tool_args or {}))
        except Exception as e:
            return f"Generate chart failed: {e}"
