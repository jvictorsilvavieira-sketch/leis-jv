#!/usr/bin/env python3
"""Robô das leis: baixa cada lei do site do Planalto e grava tudo em leis.json.
O BUSCADOR JV (aba Lei Seca) lê esse arquivo. Rodado todo dia pelo GitHub Actions."""
import hashlib, json, re, sys, time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

PASTA = Path(__file__).parent
CONFIG, SAIDA = PASTA / "leis_config.json", PASTA / "leis.json"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "pt-BR,pt;q=0.9"}
DIA_MS = 86_400_000

BOIL = re.compile(r"^(Presid[êe]ncia da Rep[úu]blica|Casa Civil|Subchefia|Mensagem de veto|Vig[êe]ncia|Texto compilado|Regulament|Convers[ãa]o|Vide\b|Ver tamb[ée]m|\(Vide|Publica[çc][ãa]o)", re.I)
HEAD = re.compile(r"^(PARTE|LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O|DISPOSI[ÇC][ÕO]ES)\b", re.I)
SUBL = re.compile(r"^(§|Par[áa]grafo|[IVXLC]+\s*[-–—]|[a-z]\)|\d+\s*[-–—.)])")
ART = re.compile(r"^Art\.?\s*\d", re.I)
ARTID = re.compile(r"^Art\.?\s*(\d+(?:\.\d+)*)\s*[º°o]?\s*(?:-\s*([A-Z]{1,2})\b)?", re.I)


def baixar(url):
    ultimo = None
    for tentativa in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=45)
            r.raise_for_status()
            try:
                return r.content.decode("utf-8")
            except UnicodeDecodeError:
                return r.content.decode("cp1252", errors="replace")
        except Exception as e:  # noqa: BLE001
            ultimo = e
            time.sleep(5 * (tentativa + 1))
    raise RuntimeError(f"não consegui baixar ({ultimo})")


def art_id(t):
    m = ARTID.match(t)
    if not m:
        return ""
    return "art-" + m.group(1).replace(".", "") + ("-" + m.group(2).upper() if m.group(2) else "")


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    for n in soup.find_all(["strike", "s", "del", "script", "style"]):
        n.decompose()  # texto antigo, já revogado/substituído
    linhas = [p.get_text("") for p in soup.find_all("p")]
    if not any(re.match(r"^\s*Art\.?\s*\d", t, re.I) for t in linhas):
        linhas = (soup.body.get_text("\n") if soup.body else "").split("\n")
    out, pre, comecou = [], [], False
    for bruto in linhas:
        t = re.sub(r"[\s\u00a0]+", " ", bruto).strip()
        if not t:
            continue
        eh_art = bool(ART.match(t))
        if comecou and re.match(r"^Bras[ií]lia,? ", t):
            break
        if not comecou:
            if eh_art or (HEAD.match(t) and len(t) < 160):
                comecou = True
                out.extend({"k": "e", "t": x} for x in pre)
            else:
                if not BOIL.match(t) and len(t) < 700 and len(pre) < 6:
                    pre.append(t)
                continue
        ult = out[-1] if out else None
        if eh_art:
            out.append({"k": "a", "n": art_id(t), "t": t})
        elif HEAD.match(t) and len(t) < 160:
            out.append({"k": "h", "t": t})
        elif ult and ult["k"] == "h" and not ult.get("c") and not SUBL.match(t) and len(t) < 140:
            ult["t"] += " — " + t
            ult["c"] = 1
        else:
            nivel = (1 if re.match(r"^(§|Par[áa]grafo)", t) else
                     2 if re.match(r"^[IVXLC]+\s*[-–—]", t) else
                     3 if re.match(r"^([a-z]\)|\d+\s*[-–—.)])", t) else 0)
            out.append({"k": "p", "t": t, "l": nivel})
    return out


def hash_itens(itens):
    return hashlib.sha1("|".join(i["t"] for i in itens).encode("utf-8")).hexdigest()[:16]


def mapa(itens):
    m, atual = {}, ""
    for i in itens:
        if i["k"] == "a":
            atual = i.get("n") or atual
            m[atual] = m.get(atual, "") + i["t"]
        elif i["k"] == "p" and atual:
            m[atual] += i["t"]
    return m


def main():
    agora = int(time.time() * 1000)
    leis = json.loads(CONFIG.read_text(encoding="utf-8"))
    antigo = {}
    if SAIDA.exists():
        try:
            antigo = {l["id"]: l for l in json.loads(SAIDA.read_text(encoding="utf-8")).get("leis", [])}
        except Exception:  # noqa: BLE001
            antigo = {}
    saida, falhas = [], 0
    for cfg in leis:
        ant = antigo.get(cfg["id"])
        try:
            itens = parse(baixar(cfg["url"]))
            if not any(i["k"] == "a" for i in itens):
                raise RuntimeError("nenhum artigo encontrado no texto baixado")
            h = hash_itens(itens)
            mudou = ant.get("mudou") if ant else None
            if ant and ant.get("items") and ant.get("hash") and ant["hash"] != h:
                a, b = mapa(ant["items"]), mapa(itens)
                alt = [k for k in b if a.get(k) != b[k]] + [k for k in a if k not in b]
                mudou = {"quando": agora, "arts": alt[:40]}
            elif mudou and agora - mudou["quando"] > 30 * DIA_MS:
                mudou = None
            saida.append({**cfg, "items": itens, "hash": h, "fetched": agora, "mudou": mudou, "erro": None})
            print(f"OK    {cfg['nome']}: {sum(i['k'] == 'a' for i in itens)} artigos" + (" (ALTERADA)" if mudou and mudou["quando"] == agora else ""))
        except Exception as e:  # noqa: BLE001
            falhas += 1
            print(f"ERRO  {cfg['nome']}: {e}", file=sys.stderr)
            if ant and ant.get("items"):
                saida.append({**ant, **cfg, "erro": f"Última verificação falhou: {e}"})
            else:
                saida.append({**cfg, "items": None, "hash": None, "fetched": None, "mudou": None, "erro": str(e)})
    SAIDA.write_text(json.dumps({"gerado": datetime.now(timezone.utc).isoformat(), "leis": saida},
                                ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if falhas == len(leis):
        sys.exit(1)


if __name__ == "__main__":
    main()
