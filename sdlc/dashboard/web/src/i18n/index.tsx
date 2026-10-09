import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { common } from "./common";

export type Lang = "pl" | "en";
export type Dict<K extends string = string> = Record<Lang, Record<K, string>>;

const LangContext = createContext<{ lang: Lang; setLang: (l: Lang) => void }>({ lang: "pl", setLang: () => {} });

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => (localStorage.getItem("lang") as Lang) || "pl");
  const setLang = (l: Lang) => {
    localStorage.setItem("lang", l);
    document.documentElement.lang = l;
    setLangState(l);
  };
  return <LangContext.Provider value={{ lang, setLang }}>{children}</LangContext.Provider>;
}

export const useLang = () => useContext(LangContext);

function format(text: string, vars?: Record<string, string | number>): string {
  return vars ? text.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? `{${k}}`)) : text;
}

/** Translator for a view-local dictionary; falls back to the common dictionary, then to the key. */
export function useT<K extends string>(dict?: Dict<K>) {
  const { lang } = useLang();
  return useCallback(
    (key: K | keyof (typeof common)["pl"], vars?: Record<string, string | number>) => {
      const local = dict?.[lang] as Record<string, string> | undefined;
      const shared = common[lang] as Record<string, string>;
      return format(local?.[key] ?? shared[key] ?? String(key), vars);
    },
    [dict, lang],
  );
}

export function useDateFormat() {
  const { lang } = useLang();
  return useCallback(
    (iso: string | number | undefined, withTime = true) => {
      if (!iso) return "—";
      const d = typeof iso === "number" ? new Date(iso * 1000) : new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso);
      return d.toLocaleString(lang === "pl" ? "pl-PL" : "en-GB", withTime
        ? { dateStyle: "short", timeStyle: "short" } : { dateStyle: "medium" });
    },
    [lang],
  );
}
