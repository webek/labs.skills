import type { Trace } from "../../api/types";
import { Empty } from "../../components/ui";
import { useT, type Dict } from "../../i18n";
import { href } from "../../router";

const dict: Dict = {
  pl: { uc: "UC", covers: "Pokrywa", tasks: "Zadania", tests: "Testy", mts: "Scenariusze ręczne", missing: "brak" },
  en: { uc: "UC", covers: "Covers", tasks: "Tasks", tests: "Tests", mts: "Manual scenarios", missing: "missing" },
};

const EMPTY_CELL = { background: "color-mix(in srgb, var(--danger) 12%, transparent)" };

function Cell({ values, link }: { values: string[]; link: (v: string) => string }) {
  const t = useT(dict);
  if (values.length === 0) return <td style={EMPTY_CELL}><span className="error">{t("missing")}</span></td>;
  return (
    <td><div className="row">{values.map((v) => <a key={v} href={link(v)}>{v.includes("/") ? <code>{v}</code> : v}</a>)}</div></td>
  );
}

/** Traceability matrix UC → covers / tasks / tests / manual scenarios; empty cells are highlighted. */
export function Matrix({ trace }: { trace: Trace }) {
  const t = useT(dict);
  if (trace.matrix.length === 0) return <Empty />;
  const byId = (id: string) => href("spec", { id });
  const byFile = (path: string) => href("spec", { path });
  return (
    <div className="card" style={{ overflowX: "auto" }}>
      <table>
        <thead>
          <tr><th>{t("uc")}</th><th>{t("title")}</th><th>{t("covers")}</th><th>{t("tasks")}</th><th>{t("tests")}</th><th>{t("mts")}</th></tr>
        </thead>
        <tbody>
          {trace.matrix.map((row) => (
            <tr key={row.uc}>
              <td><a href={byId(row.uc)}>{row.uc}</a></td>
              <td>{row.title}</td>
              <Cell values={row.covers} link={byId} />
              <Cell values={row.tasks} link={byId} />
              <Cell values={row.tests} link={byFile} />
              <Cell values={row.mts} link={byId} />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
