import { useEffect, useMemo, useRef } from "react";
import type { Config, Data, Layout } from "plotly.js";
import Plotly from "plotly.js-basic-dist-min";

type Reading = {
  timestamp: string;
  value: number | null;
  is_recovered: boolean;
};

type ReadingsPlotProps = {
  readings: Reading[];
};

const layout: Partial<Layout> = {
  autosize: true,
  height: 430,
  margin: {
    t: 18,
    r: 24,
    b: 48,
    l: 58,
  },
  paper_bgcolor: "#fffcf8",
  plot_bgcolor: "#fffcf8",
  showlegend: false,
  font: {
    color: "#7a6458",
    family: "Arial, sans-serif",
  },
  xaxis: {
    gridcolor: "#e8ded4",
    linecolor: "#7a6458",
    tickformat: "%H:%M",
    type: "date",
    zeroline: false,
  },
  yaxis: {
    gridcolor: "#e8ded4",
    linecolor: "#7a6458",
    zeroline: false,
  },
};

const config: Partial<Config> = {
  displaylogo: false,
  responsive: true,
};

export function ReadingsPlot({ readings }: ReadingsPlotProps) {
  const plotRef = useRef<HTMLDivElement | null>(null);

  const { traces, plotLayout } = useMemo(() => {
    const recoveredReadings = readings.filter((reading) => reading.is_recovered);
    const missingReadings = readings.filter((reading) => reading.value === null);
    const validValues = readings
      .filter((reading) => reading.value !== null)
      .map((reading) => reading.value as number);
    const missingMarkerY =
      validValues.length > 0 ? Math.min(...validValues) : 0;

    return {
      traces: [
        {
          x: readings.map((reading) => reading.timestamp),
          y: readings.map((reading) => reading.value),
          type: "scatter",
          mode: "lines",
          name: "значения",
          connectgaps: false,
          line: {
            color: "#8a4f35",
            width: 2,
          },
          hovertemplate: "%{x}<br>%{y}<extra></extra>",
        },
        {
          x: recoveredReadings.map((reading) => reading.timestamp),
          y: recoveredReadings.map((reading) => reading.value),
          type: "scatter",
          mode: "markers",
          name: "восстановлено",
          marker: {
            color: "rgba(110, 128, 95, 0.72)",
            line: {
              color: "#fffcf8",
              width: 1,
            },
            size: 6,
          },
          hovertemplate: "%{x}<br>%{y}<br>восстановлено<extra></extra>",
        },
        {
          x: missingReadings.map((reading) => reading.timestamp),
          y: missingReadings.map(() => missingMarkerY),
          type: "scatter",
          mode: "markers",
          name: "пропуск",
          marker: {
            color: "rgba(228, 87, 46, 0)",
            size: 12,
          },
          hovertemplate: "%{x}<br>пропуск<extra></extra>",
        },
      ] as Data[],
      plotLayout: {
        ...layout,
        shapes: missingReadings.map((reading) => ({
          type: "line",
          xref: "x",
          yref: "paper",
          x0: reading.timestamp,
          x1: reading.timestamp,
          y0: 0,
          y1: 1,
          line: {
            color: "rgba(228, 73, 46, 0.45)",
            width: 3,
          },
          layer: "below",
        })),
      } as Partial<Layout>,
    };
  }, [readings]);

  useEffect(() => {
    if (plotRef.current === null) {
      return;
    }

    Plotly.react(plotRef.current, traces, plotLayout, config);

    return () => {
      if (plotRef.current !== null) {
        Plotly.purge(plotRef.current);
      }
    };
  }, [plotLayout, traces]);

  return <div className="line-chart-plot" ref={plotRef} />;
}
