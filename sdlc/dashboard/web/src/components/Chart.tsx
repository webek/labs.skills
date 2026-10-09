import type { EChartsOption } from "echarts";
import { useEffect, useRef } from "react";

/** Apache ECharts, loaded on first use. */
export function Chart({ option, height = 260 }: { option: EChartsOption; height?: number }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let disposed = false;
    let chart: import("echarts").ECharts | undefined;
    let observer: ResizeObserver | undefined;
    import("echarts").then((echarts) => {
      if (disposed || !el.current) return;
      const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
      chart = echarts.init(el.current, dark ? "dark" : undefined, { renderer: "svg" });
      chart.setOption({ backgroundColor: "transparent", ...option });
      observer = new ResizeObserver(() => chart?.resize());
      observer.observe(el.current);
    });
    return () => {
      disposed = true;
      observer?.disconnect();
      chart?.dispose();
    };
  }, [option]);
  return <div ref={el} style={{ height, width: "100%" }} />;
}
