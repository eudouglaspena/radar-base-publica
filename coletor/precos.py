#!/usr/bin/env python3
"""Preços praticados por item: para as compras homologadas (pregão, concorrência e dispensa com disputa),
baixa os itens e o resultado de cada um (fornecedor vencedor, porte, quantidade, preço unitário homologado x estimado).

Usa /contratacoes/atualizacao do PNCP para achar as compras que mudaram no dia (a homologação é uma atualização).
Saída: <saida>/precos-AAAA-MM.jsonl.gz (acrescenta) e <saida>/precos-vistos.txt (compras já processadas).
Uso: python precos.py --de 2026-12-01 --ate 2026-12-08 --saida ../precos [--limite-min 300]
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
import json
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ler_atas as LA  # noqa: E402
from segmentos import classificar_completo  # noqa: E402

CONSULTA = "https://pncp.gov.br/api/consulta/v1"
PNCP = "https://pncp.gov.br/api/pncp/v1"
MODS = [6, 4, 8, 5, 7]


def jget(url, tent=4):
    for i in range(tent):
        corpo = LA.get(url, tentativas=1, timeout=90)
        if corpo is not None:
            if not corpo.strip():
                return None
            try:
                return json.loads(corpo)
            except json.JSONDecodeError:
                pass
        time.sleep(2 * (i + 1))
    return "ERRO"


def homologadas(dia, pular=()):
    out = []
    for m in MODS:
        pag = 1
        while True:
            q = urllib.parse.urlencode({"dataInicial": dia.strftime("%Y%m%d"), "dataFinal": dia.strftime("%Y%m%d"), "codigoModalidadeContratacao": m, "pagina": pag, "tamanhoPagina": 50})
            j = jget(f"{CONSULTA}/contratacoes/atualizacao?{q}")
            if not isinstance(j, dict):
                break
            for c in j.get("data") or []:
                if (c.get("usuarioNome") or "") in pular:
                    continue   # já vem em massa por outra fonte (ex.: Compras.gov.br em precos_massa.py)
                if (c.get("valorTotalHomologado") or 0) > 0 and (m != 8 or c.get("modoDisputaNome") == "Dispensa Com Disputa"):
                    out.append(c)
            if pag >= (j.get("totalPaginas") or 1):
                break
            pag += 1
    return out


def itens_compra(c):
    oe, uo = c.get("orgaoEntidade") or {}, c.get("unidadeOrgao") or {}
    cnpj, ano, seq = oe.get("cnpj"), c.get("anoCompra"), c.get("sequencialCompra")
    base = f"{PNCP}/orgaos/{cnpj}/compras/{ano}/{seq}/itens"
    itens, p = [], 1
    while True:
        j = jget(f"{base}?pagina={p}&tamanhoPagina=500")
        if j == "ERRO":
            return None
        lote = j if isinstance(j, list) else []
        itens += lote
        if len(lote) < 500:
            break
        p += 1
    obj = " ".join((c.get("objetoCompra") or "").split())
    linhas = []
    for it in itens:
        if not it.get("temResultado"):
            continue
        res = jget(f"{base}/{it['numeroItem']}/resultados")
        if not isinstance(res, list):
            continue
        desc = " ".join((it.get("descricao") or "").split())
        seg, sub, nat = classificar_completo(desc + " " + obj[:150])
        for r in res:
            if r.get("situacaoCompraItemResultadoNome") and "cancel" in r["situacaoCompraItemResultadoNome"].lower():
                continue
            linhas.append({
                "id": c.get("numeroControlePNCP"), "n": it.get("numeroItem"), "d": (r.get("dataResultado") or c.get("dataAtualizacao") or "")[:10],
                "uf": uo.get("ufSigla"), "mun": uo.get("municipioNome"), "org": oe.get("razaoSocial"), "mod": c.get("modalidadeNome"),
                "desc": desc[:220], "ms": it.get("materialOuServico"), "un": (it.get("unidadeMedida") or "").strip()[:20],
                "q": r.get("quantidadeHomologada") or it.get("quantidade"), "ve": it.get("valorUnitarioEstimado"),
                "vh": r.get("valorUnitarioHomologado"), "fc": r.get("niFornecedor"), "fn": (r.get("nomeRazaoSocialFornecedor") or "").strip()[:100],
                "porte": r.get("porteFornecedorNome"), "me": bool(r.get("aplicacaoBeneficioMeEpp")), "seg": seg, "sub": sub})
    return linhas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--de", required=True)
    ap.add_argument("--ate", required=True)
    ap.add_argument("--saida", required=True)
    ap.add_argument("--limite-min", type=int, default=300)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--refazer", action="store_true")
    ap.add_argument("--pular-sistema", action="append", default=[], help="ignora compras deste sistema de origem (usuarioNome no PNCP)")
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.saida, exist_ok=True)
    d, fim = dt.date.fromisoformat(a.de), dt.date.fromisoformat(a.ate)
    while d <= fim:
        arq = os.path.join(a.saida, f"precos-{d}.jsonl.gz")   # um arquivo por dia de atualização no PNCP
        if os.path.exists(arq) and not a.refazer:
            print(d, "já coletado", flush=True); d += dt.timedelta(days=1); continue
        cand = {c.get("numeroControlePNCP"): c for c in homologadas(d, set(a.pular_sistema)) if c.get("numeroControlePNCP")}
        print(d, "compras homologadas:", len(cand), flush=True)
        n_lin = n_ok = 0
        tmp = arq + ".parcial"
        with cf.ThreadPoolExecutor(a.threads) as ex, gzip.open(tmp, "wt", encoding="utf-8", errors="replace") as f:
            futs = {ex.submit(itens_compra, c): k for k, c in cand.items()}
            for i, fu in enumerate(cf.as_completed(futs), 1):
                linhas = fu.result()
                if linhas is None:
                    continue
                for l in linhas:
                    f.write(json.dumps(l, ensure_ascii=False) + "\n")
                n_lin += len(linhas); n_ok += 1
                if i % 300 == 0:
                    print(" ", i, "de", len(cand), "compras,", n_lin, "itens", round((time.time() - t0) / 60, 1), "min", flush=True)
                if time.time() - t0 > a.limite_min * 60:
                    print("tempo esgotado", flush=True)
                    for f2 in futs:
                        f2.cancel()
                    break
        os.replace(tmp, arq)
        print(json.dumps({"dia": str(d), "compras": n_ok, "itens": n_lin, "minutos": round((time.time() - t0) / 60, 1)}), flush=True)
        d += dt.timedelta(days=1)


if __name__ == "__main__":
    main()
