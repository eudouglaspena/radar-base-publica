#!/usr/bin/env python3
"""Histórico de preços em massa pela API de Dados Abertos do Compras.gov.br (módulo contratações, Lei 14.133).

Cobre as compras feitas no sistema Compras.gov.br (federais e dos municípios e estados que usam o sistema) e
publicadas no PNCP. Os demais portais ficam com precos.py (PNCP item a item). A API costuma ter algumas semanas
de atraso em relação ao PNCP.

Para um mês, baixa dia a dia:
  itens-AAAA-MM.jsonl.gz       itens incluídos no PNCP no mês que têm resultado (descrição, catálogo CATMAT/CATSER,
                               PDM, NCM, unidade, quantidade, preço estimado, vencedor e preço do resultado)
  resultados-AAAA-MM.jsonl.gz  resultados com data no mês (um por vencedor: porte, ME/EPP, UF, preço homologado)
O cruzamento dos dois (pelo id do item) é feito depois, em precos_catalogo.py.

Uso: python precos_massa.py --mes 2025-03 --saida /tmp/massa [--threads 4]
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://dadosabertos.compras.gov.br/modulo-contratacoes"
UA = {"User-Agent": "radar-base-publica/1.0 (pesquisa de precos publicos)", "Accept": "application/json"}


def get(url, tent=6):
    for i in range(tent):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None
        except Exception:  # noqa: BLE001
            pass
        time.sleep(min(60, 3 * 2 ** i))
    raise RuntimeError("falhou: " + url)


def paginas(ep, params):
    p = 1
    while True:
        j = get(f"{API}/{ep}?" + urllib.parse.urlencode({**params, "pagina": p, "tamanhoPagina": 500}))
        if not j:
            return
        yield from j.get("resultado") or []
        if p >= (j.get("totalPaginas") or 0):
            return
        p += 1


def num(x):
    try:
        return round(float(x), 4) if x is not None else None
    except (TypeError, ValueError):
        return None


def itens_dia(d):
    out = []
    # a API não devolve nada quando início = fim; pede [d, d+1] e fica só com o que foi incluído em d
    d2 = (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()
    for r in paginas("2_consultarItensContratacoes_PNCP_14133", {"dataInclusaoPncpInicial": d, "dataInclusaoPncpFinal": d2, "temResultado": "true"}):
        if (r.get("dataInclusaoPncp") or "")[:10] != d:
            continue
        desc = " ".join((r.get("descricaodetalhada") or r.get("descricaoResumida") or "").split())
        out.append({"ic": r.get("idCompraItem"), "id": r.get("idContratacaoPNCP") or r.get("numeroControlePNCPCompra"), "n": r.get("numeroItemPncp"),
                    "uasg": r.get("unidadeOrgaoCodigoUnidade"), "org": r.get("orgaoEntidadeCnpj"), "desc": desc[:300], "ms": r.get("materialOuServico"),
                    "cat": r.get("codItemCatalogo"), "pdm": r.get("codigoPdm"), "npdm": r.get("nomePdm"), "ncm": r.get("codigoNCM"),
                    "cls": r.get("codigoClasse"), "grp": r.get("codigoGrupo"), "un": (r.get("unidadeMedida") or "").strip()[:30],
                    "q": num(r.get("quantidade")), "ve": num(r.get("valorUnitarioEstimado")), "crit": r.get("criterioJulgamentoNome"),
                    "sit": r.get("situacaoCompraItemNome"), "fc": r.get("codFornecedor"), "fn": (r.get("nomeFornecedor") or "")[:120],
                    "qr": num(r.get("quantidadeResultado")), "vr": num(r.get("valorUnitarioResultado")), "dr": (r.get("dataResultado") or "")[:10],
                    "di": (r.get("dataInclusaoPncp") or "")[:10]})
    return out


def resultados_dia(d):
    out = []
    for r in paginas("3_consultarResultadoItensContratacoes_PNCP_14133", {"dataResultadoPncpInicial": d, "dataResultadoPncpFinal": d}):
        if (r.get("situacaoCompraItemResultadoNome") or "").lower().startswith("cancel"):
            continue
        out.append({"ic": r.get("idCompraItem"), "id": r.get("idContratacaoPNCP") or r.get("numeroControlePNCPCompra"), "n": r.get("numeroItemPncp"),
                    "s": r.get("sequencialResultado"), "uf": r.get("unidadeOrgaoUfSigla"), "fc": r.get("niFornecedor"),
                    "fn": (r.get("nomeRazaoSocialFornecedor") or "")[:120], "porte": r.get("porteFornecedorNome"), "nat": r.get("naturezaJuridicaNome"),
                    "me": bool(r.get("aplicacaoBeneficioMeepp")), "q": num(r.get("quantidadeHomologada")), "vh": num(r.get("valorUnitarioHomologado")),
                    "desc_pct": num(r.get("percentualDesconto")), "d": (r.get("dataResultadoPncp") or "")[:10]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mes", required=True)
    ap.add_argument("--saida", required=True)
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()
    os.makedirs(a.saida, exist_ok=True)
    t0 = time.time()
    y, m = map(int, a.mes.split("-"))
    d = dt.date(y, m, 1)
    dias = []
    while d.month == m and d <= dt.date.today():
        dias.append(d.isoformat()); d += dt.timedelta(days=1)
    tot = {}
    for nome, fn in (("itens", itens_dia), ("resultados", resultados_dia)):
        arq = os.path.join(a.saida, f"{nome}-{a.mes}.jsonl.gz")
        n = 0
        with cf.ThreadPoolExecutor(a.threads) as ex, gzip.open(arq + ".parcial", "wt", encoding="utf-8") as f:
            for dia, linhas in zip(dias, ex.map(fn, dias)):
                for l in linhas:
                    f.write(json.dumps(l, ensure_ascii=False, separators=(",", ":")) + "\n")
                n += len(linhas)
                print(nome, dia, len(linhas), f"{(time.time()-t0)/60:.1f} min", flush=True)
        os.replace(arq + ".parcial", arq)
        tot[nome] = n
    print(json.dumps({"mes": a.mes, **tot, "minutos": round((time.time() - t0) / 60, 1)}), flush=True)


if __name__ == "__main__":
    sys.exit(main())
