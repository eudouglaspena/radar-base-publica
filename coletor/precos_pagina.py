#!/usr/bin/env python3
"""Monta os arquivos da página "Preços praticados": um índice e um arquivo por subsegmento,
só com produtos (material), dos últimos N meses. Cada linha é um item homologado."""
import argparse, glob, gzip, json, os, re, datetime as dt, collections

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entrada", required=True); ap.add_argument("--saida", required=True); ap.add_argument("--meses", type=int, default=6)
    a = ap.parse_args()
    corte = (dt.date.today().replace(day=1) - dt.timedelta(days=31 * (a.meses - 1))).strftime("%Y-%m")
    arqs = sorted(f for f in glob.glob(os.path.join(a.entrada, "precos-*.jsonl.gz")) if os.path.basename(f)[7:14] >= corte)
    subs, vistos = {}, set()
    por = collections.defaultdict(list)
    for f in arqs:
        for l in gzip.open(f, "rt", encoding="utf-8", errors="replace"):
            try: r = json.loads(l)
            except json.JSONDecodeError: continue
            if r.get("ms") != "M" or not (r.get("vh") or 0) > 0: continue
            k = (r["id"], r["n"], r.get("fc"))
            if k in vistos: continue
            vistos.add(k)
            s = f"{r.get('seg') or 'Outros'}|{r.get('sub') or ''}"
            i = subs.setdefault(s, len(subs))
            m = re.match(r"(\d{14})-\d+-(\d+)/(\d{4})", r["id"] or "")
            por[i].append([r["d"], r["uf"], r["mun"], (r["org"] or "")[:80], r["desc"][:180], r["un"], r["q"], r["ve"], r["vh"], r["fn"][:70], r.get("porte") or "", 1 if r.get("me") else 0,
                           f"{m[1]}/{m[3]}/{int(m[2])}" if m else "", r["n"]])
    os.makedirs(a.saida, exist_ok=True)
    for f in glob.glob(os.path.join(a.saida, "*.json")): os.remove(f)
    idx = []
    for s, i in subs.items():
        linhas = sorted(por[i], key=lambda x: x[0], reverse=True)
        json.dump(linhas, open(os.path.join(a.saida, f"{i}.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        idx.append({"i": i, "seg": s.split("|")[0], "sub": s.split("|")[1], "n": len(linhas)})
    json.dump({"gerado_em": dt.datetime.now().isoformat(timespec="seconds"), "meses": a.meses, "desde": corte, "itens": sum(x["n"] for x in idx),
               "colunas": ["data", "uf", "municipio", "orgao", "descricao", "unidade", "quantidade", "unit_estimado", "unit_homologado", "fornecedor", "porte", "me_epp", "pncp", "item"],
               "subs": sorted(idx, key=lambda x: (x["seg"], x["sub"]))}, open(os.path.join(a.saida, "indice.json"), "w", encoding="utf-8"), ensure_ascii=False)
    tot = sum(os.path.getsize(f) for f in glob.glob(os.path.join(a.saida, "*.json")))
    print("itens", sum(x["n"] for x in idx), "arquivos", len(idx) + 1, "MB", round(tot / 1e6, 1))

if __name__ == "__main__":
    main()
