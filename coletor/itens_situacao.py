#!/usr/bin/env python3
"""Situação dos itens de licitações já publicadas (homologado, deserto, fracassado...).

Entrada: CSV com coluna id (formato do PNCP: CNPJ-1-SEQ/ANO). Saída: JSONL com o resumo por licitação
e os itens desertos/fracassados (descrição, quantidade, valor estimado).
Uso: python itens_situacao.py consultas/desertos_sp.csv saida.jsonl
"""
import concurrent.futures as cf
import csv
import json
import re
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ler_atas as LA  # noqa: E402

BASE = "https://pncp.gov.br/api/pncp/v1/orgaos/{c}/compras/{a}/{s}/itens?pagina={p}&tamanhoPagina=500"


def um(id_):
    m = re.match(r"(\d{14})-\d+-(\d+)/(\d{4})", id_)
    if not m:
        return {"id": id_, "erro": "id"}
    c, s, a = m[1], int(m[2]), m[3]
    itens, p = [], 1
    while True:
        corpo = None
        for t in range(4):
            corpo = LA.get(BASE.format(c=c, a=a, s=s, p=p), tentativas=1, timeout=90)
            if corpo is not None:
                break
            time.sleep(2 * (t + 1))
        if corpo is None:
            return {"id": id_, "erro": "falha"}
        try:
            j = json.loads(corpo) if corpo.strip() else []
        except json.JSONDecodeError:
            return {"id": id_, "erro": "json"}
        lote = j if isinstance(j, list) else (j.get("data") or [])
        itens += lote
        if len(lote) < 500:
            break
        p += 1
    sit = {}
    ruins = []
    for it in itens:
        n = (it.get("situacaoCompraItemNome") or "?").strip()
        sit[n] = sit.get(n, 0) + 1
        if re.search(r"desert|fracass", n, re.I):
            ruins.append({"n": it.get("numeroItem"), "sit": n, "desc": (it.get("descricao") or "")[:200], "qtd": it.get("quantidade"),
                          "un": it.get("unidadeMedida"), "vunit": it.get("valorUnitarioEstimado"), "vtot": it.get("valorTotal")})
    return {"id": id_, "itens": len(itens), "sit": sit, "ruins": ruins}


def main():
    ids = [r["id"] for r in csv.DictReader(open(sys.argv[1]))]
    t0 = time.time()
    with open(sys.argv[2], "w", encoding="utf-8") as f, cf.ThreadPoolExecutor(8) as ex:
        for i, r in enumerate(ex.map(um, ids), 1):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            if i % 500 == 0:
                print(i, "de", len(ids), round(time.time() - t0), "s", flush=True)


if __name__ == "__main__":
    main()
