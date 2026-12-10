#!/usr/bin/env python3
"""Arquivos da página "Preços praticados": uma pasta por dia (data do resultado), com um arquivo por subsegmento,
só produtos (material), dos últimos N dias. Assim a sincronização diária publica só os dias que mudaram."""
import argparse, glob, gzip, json, os, re, datetime as dt, collections, hashlib, shutil

def slug(s):
    return hashlib.sha1(s.encode()).hexdigest()[:8]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entrada", required=True); ap.add_argument("--saida", required=True); ap.add_argument("--dias", type=int, default=15)
    a = ap.parse_args()
    corte = (dt.date.today() - dt.timedelta(days=a.dias)).isoformat()
    hoje = dt.date.today().isoformat()
    vistos = set(); por = collections.defaultdict(lambda: collections.defaultdict(list)); nomes = {}
    for f in sorted(glob.glob(os.path.join(a.entrada, "precos-*.jsonl.gz"))):
        for l in gzip.open(f, "rt", encoding="utf-8", errors="replace"):
            try: r = json.loads(l)
            except json.JSONDecodeError: continue
            if r.get("ms") != "M" or not (r.get("vh") or 0) > 0 or (r.get("d") or "") < corte or (r.get("d") or "") > hoje: continue
            k = (r["id"], r["n"], r.get("fc"))
            if k in vistos: continue
            vistos.add(k)
            s = f"{r.get('seg') or 'Outros'}|{r.get('sub') or ''}"; sl = slug(s); nomes[sl] = s
            m = re.match(r"(\d{14})-\d+-(\d+)/(\d{4})", r["id"] or "")
            por[r["d"]][sl].append([r["d"], r["uf"], (r["mun"] or "")[:40], (r["org"] or "")[:70], r["desc"][:160], r["un"], r["q"], r["ve"], r["vh"], (r["fn"] or "")[:60],
                                   (r.get("porte") or "")[:12], 1 if r.get("me") else 0, f"{m[1]}/{m[3]}/{int(m[2])}" if m else "", r["n"]])
    if os.path.isdir(a.saida): shutil.rmtree(a.saida)
    os.makedirs(a.saida)
    dias, cont = [], collections.Counter()
    for d in sorted(por, reverse=True):
        os.makedirs(os.path.join(a.saida, d))
        subs = {}
        for sl, linhas in por[d].items():
            txt = json.dumps(linhas, ensure_ascii=False, separators=(",", ":"))
            open(os.path.join(a.saida, d, sl + ".json"), "w", encoding="utf-8").write(txt)
            subs[sl] = len(linhas); cont[sl] += len(linhas)
        h = hashlib.sha1(json.dumps(sorted(subs.items())).encode() + str(sum(subs.values())).encode()).hexdigest()[:10]
        dias.append({"d": d, "h": h, "subs": subs})
    idx = {"gerado_em": dt.datetime.now().isoformat(timespec="seconds"), "janela_dias": a.dias, "desde": corte, "itens": sum(cont.values()),
           "colunas": ["data", "uf", "municipio", "orgao", "descricao", "unidade", "quantidade", "unit_estimado", "unit_homologado", "fornecedor", "porte", "me_epp", "pncp", "item"],
           "subs": sorted([{"s": sl, "seg": nomes[sl].split("|")[0], "sub": nomes[sl].split("|")[1], "n": n} for sl, n in cont.items()], key=lambda x: (x["seg"], x["sub"])),
           "dias": dias}
    json.dump(idx, open(os.path.join(a.saida, "indice.json"), "w", encoding="utf-8"), ensure_ascii=False)
    tot = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(a.saida) for f in fs)
    print("itens", idx["itens"], "dias", len(dias), "MB", round(tot / 1e6, 1))

if __name__ == "__main__":
    main()
