"""Garante que cada filme fique ligado ao proprio codigo IMDb, nunca ao de outro de mesmo nome.

Reune as regras de ano usadas pelo sync_vod.py: escolher a ficha salva, achar o codigo,
conferir o codigo em duas fontes (Cinemeta e Wikidata) e guardar a duracao oficial.
"""

from __future__ import annotations

import concurrent.futures
import re
import time
import urllib.parse
from typing import Any

try:
    from . import common
except ImportError:
    import common

WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"
DIA = 86400
ESPERA_DURACAO = 30 * DIA
ESPERA_BUSCA = 14 * DIA
LONGE_SEM_WIKIDATA = 5
CURTOS = ("dramas curtos", "doramas curtos", "reels shorts")
HORAS_RE = re.compile(r"(\d+)\s*h", re.I)
MINUTOS_RE = re.compile(r"(\d+)\s*m", re.I)


def drama_curto(categorias: list[str] | None) -> bool:
    """Diz se o titulo e um drama curto de celular, que nao existe nas bases de cinema."""
    texto = common.normalize_ascii(" ".join(categorias or []))
    return any(c in texto for c in CURTOS)


def perto(a: Any, b: Any, folga: int = 1) -> bool:
    x, y = common.to_int(a), common.to_int(b)
    return bool(x and y) and abs(x - y) <= folga


def ano_no_nome(titulo: str, ano: Any) -> bool:
    """O ano faz parte do nome ("1992", "A Rebeliao de 1907") e por isso nao vale como ano do filme."""
    return bool(ano) and str(ano) in str(titulo or "")


def ano_confiavel(item: dict[str, Any]) -> int | None:
    ano = common.to_int(item.get("year"))
    return None if not ano or ano_no_nome(str(item.get("title") or ""), ano) else ano


def indexar(
    fichas: dict[str, dict[str, Any]], lista: list[dict[str, Any]] | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Agrupa as fichas salvas pelo nome, sem o ano, e anota as que ja tem dono na lista."""
    donos = {x["key"] for x in lista or []}
    por_nome: dict[str, dict[int, dict[str, Any]]] = {}
    for f in fichas.values():
        nome = str(f.get("key") or "").split("|", 1)[0]
        if nome:
            por_nome.setdefault(nome, {})[id(f)] = f
    indice = {k: list(v.values()) for k, v in por_nome.items()}
    for nome, grupo in list(indice.items()):
        indice["livres:" + nome] = [f for f in grupo if f.get("key") not in donos]
    return indice


def riqueza(f: dict[str, Any]) -> tuple[int, int, int]:
    img = f.get("image") or {}
    return (
        1 if f.get("imdbId") else 0,
        sum(1 for x in (img.get("backdrop"), img.get("logo"), f.get("summary")) if x),
        common.to_int(f.get("year"), 0) or 0,
    )


def ficha_salva(indice: dict[str, list[dict[str, Any]]], item: dict[str, Any]) -> dict[str, Any]:
    """Acha a ficha salva deste filme, sem nunca usar a de outro filme de mesmo nome."""
    grupo = indice.get(item["titleKey"]) or []
    for f in grupo:
        if f.get("key") == item["key"]:
            return f
    ano = common.to_int(item.get("year"))
    if ano:
        servem = [f for f in grupo if perto(f.get("year"), ano)]
        servem.sort(key=lambda f: abs(int(f["year"]) - ano))
        return servem[0] if servem else {}
    grupo = indice.get("livres:" + item["titleKey"]) or grupo
    anos = [y for y in (common.to_int(f.get("year")) for f in grupo) if y]
    if anos and max(anos) - min(anos) > 1:
        return {}
    return max(grupo, key=riqueza) if grupo else {}


def achar_no_imdb(lookup: dict[str, dict[str, Any]], item: dict[str, Any], cached: dict[str, Any]) -> dict[str, Any] | None:
    """Procura no indice do IMDb por nome e ano, com no maximo 1 ano de diferenca."""
    nome = f"movie:{item['titleKey']}"
    ano = ano_confiavel(item)
    if ano:
        hit = next((lookup[k] for k in (f"{nome}:{ano}", f"{nome}:{ano - 1}", f"{nome}:{ano + 1}") if k in lookup), None)
        if hit is None and perto((lookup.get(nome) or {}).get("year"), ano):
            hit = lookup[nome]
    else:
        ano = common.to_int(item.get("year")) or common.to_int(cached.get("year"))
        hit = lookup.get(f"{nome}:{ano}") if ano else None
        hit = hit or lookup.get(nome)
    return None if hit and hit.get("imdbId") in rejeitados(cached) else hit


def rejeitados(ficha: dict[str, Any]) -> list[str]:
    return [str(x) for x in ficha.get("imdbRejected") or []]


def mesmo_nome(titulo: str, outro: Any) -> bool:
    k = common.title_key(titulo)
    return bool(k) and k == common.title_key(str(outro or ""))


def julgar(titulo: str, ano: Any, meta: dict[str, Any] | None, fato: dict[str, Any] | None) -> str:
    """Compara o ano do filme com o ano do codigo: 'certo', 'errado' ou 'duvida'.

    So e 'errado' quando todas as fontes concordam. Sem a Wikidata, exige distancia maior,
    porque o Cinemeta e o IMDb as vezes trazem o ano do lancamento em outro pais.
    """
    ano = common.to_int(ano)
    cm = common.extract_year((meta or {}).get("releaseInfo") or (meta or {}).get("year"))
    im = (fato or {}).get("imdbFileYear")
    wd = (fato or {}).get("years")
    if not ano or not (cm or im or wd):
        return "duvida"
    wd_perto = bool(wd) and wd[0] - 1 <= ano <= wd[1] + 1
    if perto(cm, ano) or perto(im, ano) or wd_perto:
        return "certo"
    cm = min((a for a in (cm, im) if a), key=lambda a: abs(a - ano), default=None)
    if ano_no_nome(titulo, ano) or not cm:
        return "duvida"
    if perto(cm, ano, 2) and mesmo_nome(titulo, (meta or {}).get("name")):
        return "duvida"
    if wd or abs(cm - ano) > LONGE_SEM_WIKIDATA:
        return "errado"
    return "duvida"


def ano_do_codigo(ano: Any, meta: dict[str, Any] | None, fato: dict[str, Any] | None) -> int | None:
    """Ano do codigo IMDb; havendo mais de um, o mais perto do ano do filme."""
    anos = [common.extract_year((meta or {}).get("releaseInfo") or (meta or {}).get("year"))]
    anos += list((fato or {}).get("years") or []) + [(fato or {}).get("imdbFileYear")]
    anos = [a for a in anos if a]
    ano = common.to_int(ano)
    if not anos:
        return None
    return min(anos, key=lambda a: abs(a - ano)) if ano else anos[0]


def limpar(ficha: dict[str, Any], codigo: str) -> dict[str, Any]:
    """Tira da ficha tudo o que veio do filme errado e anota o codigo para ele nao voltar."""
    return {
        "key": ficha.get("key"),
        "title": ficha.get("title"),
        "year": ficha.get("year"),
        "imdbRejected": list(dict.fromkeys(rejeitados(ficha) + [codigo])),
    }


def minutos(texto: Any) -> int | None:
    """Converte "123 min" ou "2h 3min" em minutos."""
    t = str(texto or "")
    h, m = HORAS_RE.search(t), MINUTOS_RE.search(t)
    total = (int(h[1]) * 60 if h else 0) + (int(m[1]) if m else 0)
    return total if 40 <= total <= 600 else None


def precisa_conferir(ficha: dict[str, Any], codigo: str, agora: int) -> bool:
    """Filme com codigo ainda sem duracao ou sem ano conferido, fora do prazo de espera."""
    if not codigo:
        return False
    if ficha.get("imdbId") == codigo and ficha.get("runtime") and ficha.get("imdbYear"):
        return False
    return ficha.get("imdbId") != codigo or agora - (common.to_int(ficha.get("runtimeChecked"), 0) or 0) > ESPERA_DURACAO


def pode_buscar(ficha: dict[str, Any], agora: int) -> bool:
    return agora - (common.to_int(ficha.get("searchedAt"), 0) or 0) > ESPERA_BUSCA


def escolher_resultado(titulo: str, ano: int | None, metas: list[Any]) -> dict[str, Any] | None:
    """Escolhe o filme certo entre os 5 primeiros resultados da busca, ou nenhum."""
    lista = [m for m in metas[:5] if isinstance(m, dict) and str(m.get("imdb_id") or m.get("id") or "").startswith("tt")]
    iguais = [m for m in lista if mesmo_nome(titulo, m.get("name"))]
    if not ano:
        return iguais[0] if len(iguais) == 1 else None
    def do_ano(l: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [m for m in l if perto(common.extract_year(m.get("releaseInfo") or m.get("year")), ano)]
    certos = do_ano(iguais) or do_ano(lista)
    return certos[0] if len(certos) == 1 else None


def fatos_da_wikidata(codigos: list[str], lote: int = 120) -> dict[str, dict[str, Any]]:
    """Le ano e duracao na Wikidata (CC0), em lotes."""
    unicos = [c for c in dict.fromkeys(codigos) if re.fullmatch(r"tt\d+", c or "")]
    lotes = [unicos[i : i + lote] for i in range(0, len(unicos), lote)]

    def ler(parte: list[str]) -> list[dict[str, Any]]:
        valores = " ".join(f'"{c}"' for c in parte)
        consulta = (
            "SELECT ?i (MIN(YEAR(?d)) AS ?a) (MAX(YEAR(?d)) AS ?b) (MIN(?s) AS ?t) WHERE { "
            f"VALUES ?i {{ {valores} }} ?f wdt:P345 ?i . OPTIONAL {{ ?f wdt:P577 ?d }} "
            "OPTIONAL { ?f p:P2047/psn:P2047/wikibase:quantityAmount ?s } } GROUP BY ?i"
        )
        url = f"{WIKIDATA_SPARQL_URL}?{urllib.parse.urlencode({'query': consulta, 'format': 'json'})}"
        dados = common.fetch_json(url, headers={"Accept": "application/sparql-results+json"}, timeout=40)
        time.sleep(0.25)
        return ((dados.get("results") or {}).get("bindings") or []) if isinstance(dados, dict) else []

    saida: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for linhas in pool.map(ler, lotes):
            for x in linhas:
                valor = lambda n: (x.get(n) or {}).get("value")
                a, b, s = common.to_int(valor("a")), common.to_int(valor("b")), common.to_float(valor("t"))
                m = round(s / 60) if s else 0
                saida[valor("i")] = {"years": (a, b) if a and b else None, "runtime": m if 40 <= m <= 600 else None}
    return saida


def codigos_repetidos(filmes: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Codigos usados em filmes com mais de 1 ano de distancia entre si."""
    grupos: dict[str, list[dict[str, Any]]] = {}
    for f in filmes:
        if f.get("imdbId") and ano_confiavel(f):
            grupos.setdefault(f["imdbId"], []).append(f)
    return {c: l for c, l in grupos.items() if max(int(f["year"]) for f in l) - min(int(f["year"]) for f in l) > 1}
