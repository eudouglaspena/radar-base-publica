#!/usr/bin/env python3
"""Dados cadastrais da Receita Federal (CNPJ, dados abertos) para as empresas da base de derrotados.

Lê os arquivos mensais da Receita (Empresas, Estabelecimentos, Sócios, Simples e as tabelas de códigos), já baixados
numa pasta, e guarda só as empresas pedidas: razão social, nome fantasia, situação cadastral, abertura, porte,
Simples/MEI, capital social, natureza jurídica, atividade principal, endereço, telefones, e-mail e sócios
(nome e qualificação; o CPF parcial e a faixa etária dos sócios não são guardados).

Uso: python receita.py --zips /tmp/rf --cnpjs lista.txt --saida receita.json [--mes 2026-12]
"""
import argparse, csv, datetime as dt, io, json, os, re, zipfile

SIT = {"01": "Nula", "02": "Ativa", "03": "Suspensa", "04": "Inapta", "08": "Baixada"}
PORTE = {"00": "Não informado", "01": "ME", "03": "EPP", "05": "Demais"}


def linhas(zips, prefixo):
    for nome in sorted(os.listdir(zips)):
        if not nome.startswith(prefixo) or not nome.endswith(".zip"):
            continue
        with zipfile.ZipFile(os.path.join(zips, nome)) as z:
            for interno in z.namelist():
                with z.open(interno) as f:
                    for raw in f:
                        yield raw


def campos(raw):
    return next(csv.reader([raw.decode("latin-1")], delimiter=";", quotechar='"'))


def tabela(zips, prefixo):
    out = {}
    for raw in linhas(zips, prefixo):
        c = campos(raw)
        if len(c) >= 2:
            out[c[0]] = c[1]
    return out


def tel(ddd, n):
    n = re.sub(r"\D", "", n or ""); ddd = re.sub(r"\D", "", ddd or "")
    return f"({ddd}) {n[:-4]}-{n[-4:]}" if len(n) >= 8 and n.strip("0") else ""


def extrair(zips, alvo):
    """Lê os zips presentes na pasta e devolve só as linhas das empresas pedidas (ainda sem juntar)."""
    bases = {c[:8].encode() for c in alvo}
    emp, simp, soc, est = {}, {}, {}, {}
    for raw in linhas(zips, "Empresas"):
        if raw[1:9] in bases:
            c = campos(raw); emp[c[0]] = c[1:7]
    for raw in linhas(zips, "Simples"):
        if raw[1:9] in bases:
            c = campos(raw); simp[c[0]] = [c[1], c[4]]
    for raw in linhas(zips, "Socios"):
        if raw[1:9] in bases:
            c = campos(raw); soc.setdefault(c[0], []).append([c[2].strip(), c[4], c[5][:4] if c[5] else ""])
    for raw in linhas(zips, "Estabelecimentos"):
        if raw[1:9] in bases:
            c = campos(raw)
            if c[0] + c[1] + c[2] in alvo:
                est[c[0] + c[1] + c[2]] = c
    return {"emp": emp, "simp": simp, "soc": soc, "est": est}


def montar(partes, tabs, mes):
    emp, simp, soc, est = {}, {}, {}, {}
    for p in partes:
        emp.update(p["emp"]); simp.update(p["simp"]); est.update(p["est"])
        for k, v in p["soc"].items(): soc.setdefault(k, []).extend(v)
    mun, cnae, nat, qual = tabs
    out = {}
    for cnpj, c in est.items():
        b = c[0]; e = emp.get(b); s = simp.get(b) or ["", ""]
        end = " ".join(x for x in [c[13], c[14]] if x).strip()
        end = end + (", " + c[15] if c[15] else "") + (" - " + c[16] if c[16] else "")
        out[cnpj] = {"razao": e[0] if e else "", "fantasia": c[4], "matriz": c[3] == "1", "situacao": SIT.get(c[5], c[5]),
                     "desde": f"{c[6][:4]}-{c[6][4:6]}-{c[6][6:]}" if len(c[6]) == 8 else "",
                     "abertura": f"{c[10][:4]}-{c[10][4:6]}-{c[10][6:]}" if len(c[10]) == 8 else "",
                     "porte": "MEI" if s[1] == "S" else (PORTE.get(e[4], e[4]) if e else ""), "simples": s[0] == "S",
                     "capital": float((e[3] or "0").replace(".", "").replace(",", ".") or 0) if e else None,
                     "natureza": nat.get(e[1], e[1]) if e else "", "cnae": c[11], "atividade": cnae.get(c[11], ""),
                     "endereco": end.strip(), "bairro": c[17], "cep": c[18], "uf": c[19], "municipio": mun.get(c[20], c[20]),
                     "telefones": [t for t in (tel(c[21], c[22]), tel(c[23], c[24])) if t], "email": (c[27] or "").strip().lower(),
                     "socios": [[n, qual.get(q, q)] for n, q, _ in sorted(soc.get(b, []), key=lambda x: x[2])[:6]]}
    return {"mes_receita": mes, "gerado_em": dt.datetime.now().isoformat(timespec="seconds"), "empresas": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", required=True); ap.add_argument("--cnpjs", required=True); ap.add_argument("--saida", required=True)
    ap.add_argument("--mes", default="")
    ap.add_argument("--so-extrair", action="store_true", help="só extrai as linhas das empresas pedidas (parte de um job em paralelo)")
    ap.add_argument("--juntar", nargs="*", default=None, help="arquivos de partes extraídas para juntar (as tabelas de códigos vêm de --zips)")
    a = ap.parse_args()
    alvo = {re.sub(r"\D", "", l) for l in open(a.cnpjs) if len(re.sub(r"\D", "", l)) == 14}
    print("CNPJs pedidos", len(alvo), flush=True)
    if a.so_extrair:
        p = extrair(a.zips, alvo)
        json.dump(p, open(a.saida, "w", encoding="utf-8"), ensure_ascii=False)
        print({k: len(v) for k, v in p.items()}, flush=True); return
    tabs = (tabela(a.zips, "Municipios"), tabela(a.zips, "Cnaes"), tabela(a.zips, "Naturezas"), tabela(a.zips, "Qualificacoes"))
    partes = [json.load(open(f, encoding="utf-8")) for f in a.juntar] if a.juntar is not None else [extrair(a.zips, alvo)]
    res = montar(partes, tabs, a.mes)
    out = res["empresas"]
    json.dump(res, open(a.saida, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("estabelecimentos encontrados", len(out), "de", len(alvo), "| com e-mail", sum(1 for v in out.values() if v["email"]),
          "| com telefone", sum(1 for v in out.values() if v["telefones"]), "| ativas", sum(1 for v in out.values() if v["situacao"] == "Ativa"),
          "| MB", round(os.path.getsize(a.saida) / 1e6, 1), flush=True)


if __name__ == "__main__":
    main()
