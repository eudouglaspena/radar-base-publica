#!/usr/bin/env python3
"""Catálogo de produtos e serviços com histórico de preços, a partir do histórico em massa (precos_massa.py).

Cada produto é um código do catálogo do governo (CATMAT para materiais, CATSER para serviços). Para cada código:
nome, unidade mais usada, quantas compras, preço mediano (geral e últimos 12 meses), faixa (p25–p75), série mensal,
preço por UF, quem mais vence (com preço mediano), % ganho por ME/EPP, desconto mediano sobre o estimado e as
últimas compras. Preços com unidade diferente da mais usada ficam fora das estatísticas (não são comparáveis), e
valores 20 vezes acima ou abaixo da mediana são descartados como erro de digitação/unidade.

Entrada: --massa (itens-*.jsonl.gz e resultados-*.jsonl.gz), --mercado (meses/*.jsonl.gz da base de mercado, para
UF, município e nome do órgão).
Saída (--saida):
  indice-M.json / indice-S.json  [código, nome, unidade, compras, mediana 12m (ou geral), última compra] de materiais / serviços
  d/NN.json                      detalhes por código (NN = código % 100)
  meta.json                      contagens, colunas e hash de cada arquivo
Uso: python precos_catalogo.py --massa /tmp/massa --mercado /tmp/mercado/meses --saida /tmp/catalogo
"""
import argparse, collections, datetime as dt, glob, gzip, hashlib, json, os, re, statistics, tempfile

SHARDS = 100


def unN(u):
    n = re.sub(r"[^a-z0-9 ]", "", (u or "").lower().translate(str.maketrans("áàâãéêíóôõúç", "aaaaeeiooouc"))).strip()
    if re.fullmatch(r"(un|und|unid|unidade|unidades|u|uni|pc|pca|peca|pecas|unidade de fornecimento)", n): return "UN"
    if re.fullmatch(r"(cx|caixa|caixas)", n): return "CX"
    if re.fullmatch(r"(kg|quilo|quilograma|quilogramas)", n): return "KG"
    if re.fullmatch(r"(lt|l|litro|litros)", n): return "L"
    if re.fullmatch(r"(m|metro|metros)", n): return "M"
    if re.fullmatch(r"(pct|pacote|pacotes)", n): return "PCT"
    if re.fullmatch(r"(mes|meses|mensal)", n): return "MÊS"
    if re.fullmatch(r"(serv|servico|servicos|sv)", n): return "SERVIÇO"
    return (u or "").strip().upper()[:20]


def q(a, p):
    if not a: return None
    s = sorted(a); i = (len(s) - 1) * p; lo = int(i); hi = min(lo + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (i - lo), 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--massa", required=True); ap.add_argument("--mercado", required=True); ap.add_argument("--saida", required=True)
    ap.add_argument("--max-detalhes", type=int, default=40000)
    ap.add_argument("--min", type=int, default=3, help="mínimo de licitações diferentes para entrar no catálogo")
    a = ap.parse_args()
    os.makedirs(os.path.join(a.saida, "d"), exist_ok=True)
    lic = {}
    for f in sorted(glob.glob(os.path.join(a.mercado, "*.jsonl.gz"))):
        if "contratos" in f: continue
        for l in gzip.open(f, "rt", encoding="utf-8", errors="replace"):
            try: r = json.loads(l)
            except json.JSONDecodeError: continue
            lic[r["id"]] = (r.get("uf") or "", (r.get("mun") or "")[:40], (r.get("org") or "")[:70])
    print("licitações conhecidas", len(lic), flush=True)
    res = {}
    for f in sorted(glob.glob(os.path.join(a.massa, "resultados-*.jsonl.gz"))):
        for l in gzip.open(f, "rt", encoding="utf-8", errors="replace"):
            try: r = json.loads(l)
            except json.JSONDecodeError: continue
            if r.get("s") in (None, 1):
                res[r["ic"]] = ((r.get("uf") or ""), 1 if r.get("me") else 0, (r.get("porte") or "")[:6])
    print("resultados", len(res), flush=True)
    tmp = tempfile.mkdtemp()
    outs = [open(os.path.join(tmp, f"{i:02d}.jsonl"), "w", encoding="utf-8") for i in range(SHARDS)]
    vistos = set(); n = 0
    for f in sorted(glob.glob(os.path.join(a.massa, "itens-*.jsonl.gz"))):
        for l in gzip.open(f, "rt", encoding="utf-8", errors="replace"):
            try: r = json.loads(l)
            except json.JSONDecodeError: continue
            cat, vr = r.get("cat"), r.get("vr")
            if not cat or not vr or vr <= 0 or r["ic"] in vistos or "cancel" in (r.get("sit") or "").lower() or "anulad" in (r.get("sit") or "").lower():
                continue
            vistos.add(r["ic"])
            uf, mun, org = lic.get(r.get("id"), ("", "", ""))
            ru = res.get(r["ic"])
            if ru and not uf: uf = ru[0]
            linha = [int(cat), r.get("ms"), (r.get("desc") or "")[:160], r.get("npdm") or "", unN(r.get("un")), (r.get("dr") or r.get("di") or "")[:10],
                     uf, mun, org, r.get("qr") or r.get("q"), vr, r.get("ve"), (r.get("fn") or "")[:70], r.get("fc") or "", ru[1] if ru else None, r.get("id")]
            outs[int(cat) % SHARDS].write(json.dumps(linha, ensure_ascii=False, separators=(",", ":")) + "\n"); n += 1
    for o in outs: o.close()
    del vistos, res, lic
    print("itens com preço", n, flush=True)
    hoje = dt.date.today(); corte12 = (hoje - dt.timedelta(days=365)).isoformat(); corte_serie = (hoje - dt.timedelta(days=3 * 365)).isoformat()[:7]
    indice = {"M": [], "S": []}; hashes = {}; nprod = 0
    for i in range(SHARDS):
        por = collections.defaultdict(list)
        for l in open(os.path.join(tmp, f"{i:02d}.jsonl"), encoding="utf-8"):
            r = json.loads(l); por[r[0]].append(r)
        det = {}
        for cat, rs in por.items():
            if len(rs) < a.min: continue
            un = collections.Counter(r[4] for r in rs).most_common(1)[0][0]
            rs = [r for r in rs if r[4] == un]
            med0 = statistics.median(r[10] for r in rs)
            rs = [r for r in rs if med0 / 20 <= r[10] <= med0 * 20]
            if len(rs) < a.min: continue
            rs.sort(key=lambda r: r[5], reverse=True)
            # uma licitação grande (ex.: 500 lotes do mesmo código) não pode dominar: estatísticas sobre a mediana de cada licitação
            pl = collections.defaultdict(list)
            for r in rs: pl[r[15] or r[5]].append(r)
            if len(pl) < a.min: continue
            lic_med = [(v[0][5], v[0][6], statistics.median(x[10] for x in v), v) for v in pl.values()]
            vals = [m for _, _, m, _ in lic_med]; v12 = [m for d, _, m, _ in lic_med if d >= corte12]
            nome = collections.Counter(r[2] for r in rs).most_common(1)[0][0]
            serie = collections.defaultdict(list)
            for d, _, m, _ in lic_med:
                if d[:7] >= corte_serie: serie[d[:7]].append(m)
            ufs = collections.defaultdict(list)
            for _, u, m, _ in lic_med:
                if u: ufs[u].append(m)
            forn = collections.defaultdict(list); fnome = {}
            for r in rs:
                k = r[13] or r[12]; forn[k].append(r[10]); fnome[k] = r[12]
            desc = [1 - r[10] / r[11] for r in rs if r[11] and r[11] > 0 and 0 < r[10] <= r[11] * 3]
            mes = [r[14] for r in rs if r[14] is not None]
            ult = [v[0] for _, _, _, v in sorted(lic_med, key=lambda x: x[0], reverse=True)[:6]]
            det[cat] = {"n": len(rs), "lic": len(pl), "nome": nome, "pdm": rs[0][3], "un": un, "ms": rs[0][1],
                        "med": q(vals, .5), "p25": q(vals, .25), "p75": q(vals, .75), "min": min(r[10] for r in rs), "max": max(r[10] for r in rs),
                        "med12": q(v12, .5), "n12": len(v12),
                        "serie": [[m, q(v, .5), len(v)] for m, v in sorted(serie.items())],
                        "uf": sorted([[u, q(v, .5), len(v)] for u, v in ufs.items()], key=lambda x: -x[2])[:12],
                        "forn": [[k, fnome[k], len(v), q(v, .5)] for k, v in sorted(forn.items(), key=lambda kv: -len(kv[1]))[:5]],
                        "me": round(sum(mes) / len(mes), 3) if mes else None, "desc": q(desc, .5),
                        "ult": [[r[5], r[6], r[7], r[8], r[9], r[10], r[11], r[12], r[15]] for r in ult]}
            indice[rs[0][1] if rs[0][1] in ("M", "S") else "M"].append([cat, nome[:110], un, len(pl), q(v12, .5) if len(v12) >= 3 else q(vals, .5), rs[0][5]])
        json.dump(det, open(os.path.join(tmp, f"det{i:02d}.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        nprod += len(det)
    # detalhes só para os produtos mais comprados (o resto fica só no índice), para caber na página
    contagens = sorted((x[3] for v in indice.values() for x in v), reverse=True)
    corte_det = contagens[a.max_detalhes - 1] if len(contagens) > a.max_detalhes else 0
    ndet = 0
    for i in range(SHARDS):
        det = {k: v for k, v in json.load(open(os.path.join(tmp, f"det{i:02d}.json"), encoding="utf-8")).items() if v["lic"] > corte_det}
        ndet += len(det)
        txt = json.dumps(det, ensure_ascii=False, separators=(",", ":"))
        open(os.path.join(a.saida, "d", f"{i:02d}.json"), "w", encoding="utf-8").write(txt)
        hashes[f"d/{i:02d}"] = hashlib.sha1(txt.encode()).hexdigest()[:10]
    for k, v in indice.items():
        v.sort(key=lambda x: -x[3])
        txt = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
        open(os.path.join(a.saida, f"indice-{k}.json"), "w", encoding="utf-8").write(txt)
        hashes[f"indice-{k}"] = hashlib.sha1(txt.encode()).hexdigest()[:10]
    meses = sorted(os.path.basename(f)[6:13] for f in glob.glob(os.path.join(a.massa, "itens-*.jsonl.gz")))
    meta = {"gerado_em": dt.datetime.now().isoformat(timespec="seconds"), "produtos": nprod, "com_detalhes": ndet, "detalhe_minimo_licitacoes": corte_det + 1, "materiais": len(indice["M"]), "servicos": len(indice["S"]),
            "compras": n, "de": meses[0] if meses else None, "ate": meses[-1] if meses else None, "shards": SHARDS,
            "indice_colunas": ["codigo", "nome", "unidade", "licitacoes", "preco_mediano", "ultima"],
            "ult_colunas": ["data", "uf", "municipio", "orgao", "quantidade", "unitario", "estimado", "fornecedor", "licitacao"], "h": hashes}
    json.dump(meta, open(os.path.join(a.saida, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
    tot = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(a.saida) for f in fs)
    print(json.dumps({k: meta[k] for k in ("produtos", "com_detalhes", "materiais", "servicos", "compras", "de", "ate")}), "MB", round(tot / 1e6, 1), flush=True)


if __name__ == "__main__":
    main()
