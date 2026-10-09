import type { GateInfo, PhaseInfo } from "../api/types";
import { useT } from "../i18n";

/** Phases with gates between them; gate keys come from /api/state ("G1": "requirements", ...). */
export function PhaseBar({ order, phases, gates, gateAfter, current }: {
  order: string[]; phases: Record<string, PhaseInfo>; gates: Record<string, GateInfo>;
  gateAfter: Record<string, string>; current: string | null;
}) {
  const t = useT();
  const gateFor = Object.fromEntries(Object.entries(gateAfter).map(([g, phase]) => [phase, g]));
  return (
    <ol className="phasebar">
      {order.map((p) => {
        const status = phases[p]?.status ?? "not-started";
        const gate = gateFor[p];
        return (
          <li key={p} className={`phase phase-${status}${p === current ? " current" : ""}`}>
            <span className="phase-name">{t(`phase.${p}` as never)}</span>
            {gate && (
              <span className={`gate gate-${gates[gate]?.status ?? "pending"}`} title={`${gate}: ${t(`gate.${gates[gate]?.status ?? "pending"}` as never)}`}>
                {gate}
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
