#!/usr/bin/env python3
"""Monta os arquivos leves que o app baixa a partir dos shards ja prontos.

- data/indice.tsv: um indice unico (ano, nota, generos e capa) para o app nao
  precisar baixar todas as fichas so para organizar o catalogo.
- data/detalhes/{filmes,series}/NNN.json: as mesmas fichas em 512 pacotes de
  tamanho parecido. O app baixa so o do titulo que a pessoa abriu.

Nao apaga nem altera os shards antigos: apps ja instalados continuam lendo eles.
Sem data nos arquivos: se nada mudou, o conteudo e identico e ninguem baixa de novo.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import common

CABECALHO = "indice\t1"
PACOTES = 512  # mudar isto quebra os apps instalados
SEM_FIM = re.compile(r"dorama|anime|novela|turc|k-?drama", re.IGNORECASE)


def pacote(chave: str) -> str:
    """Numero do pacote de um titulo (o app faz a mesma conta). Sem o ano da chave."""
    return f"{zlib.crc32(chave.split('|', 1)[0].encode('utf-8')) % PACOTES:03x}"


def campo(valor: Any) -> str:
    return re.sub(r"\s+", " ", str(valor if valor is not None else "")).strip()


def capa(ficha: dict[str, Any]) -> str:
    imagem = ficha.get("image")
    return campo(imagem.get("poster")) if isinstance(imagem, dict) else ""


def linha_filme(f: dict[str, Any]) -> str:
    generos = ",".join(campo(g).replace(",", " ") for g in f.get("genres") or [])
    return "\t".join(("f", campo(f.get("key")), str(common.to_int(f.get("year"), 0) or 0),
                      f"{common.to_float(f.get('rating'), 0.0) or 0.0:.1f}", generos, capa(f)))


def linha_serie(s: dict[str, Any]) -> str:
    sem_fim = any(SEM_FIM.search(str(c)) for c in s.get("categories") or [])
    return "\t".join(("s", campo(s.get("key")), "1" if sem_fim else "0", capa(s)))


def gravar_se_mudou(caminho: Path, texto: str) -> bool:
    novo = texto.encode("utf-8")
    if caminho.is_file() and caminho.read_bytes() == novo:
        return False
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{caminho.stem}_", suffix=".tmp", dir=str(caminho.parent))
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(novo)
        os.replace(tmp, caminho)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return True


def ler_fichas(pasta: Path) -> list[dict[str, Any]] | None:
    """None quando falta ou esta quebrado algum shard: melhor nao mexer em nada."""
    arquivos = sorted(pasta.glob("*.json"))
    fichas: list[dict[str, Any]] = []
    for arq in arquivos:
        d = common.load_json_file(arq, {})
        if not isinstance(d.get("items"), list):
            return None
        fichas.extend(x for x in d["items"] if isinstance(x, dict) and x.get("key"))
    return fichas or None


def empacotar(data: Path) -> dict[str, int]:
    filmes, series = ler_fichas(data / "filmes"), ler_fichas(data / "series")
    if filmes is None or series is None:
        raise RuntimeError("shards incompletos: arquivos leves mantidos como estavam")
    total = {"escritos": 0, "iguais": 0}
    for tipo, fichas in (("filmes", filmes), ("series", series)):
        grupos: dict[str, list[dict[str, Any]]] = {f"{n:03x}": [] for n in range(PACOTES)}
        for f in fichas:
            grupos[pacote(str(f["key"]))].append(f)
        destino = data / "detalhes" / tipo
        for nome, itens in grupos.items():
            itens.sort(key=lambda x: str(x["key"]))
            texto = json.dumps({"items": itens}, ensure_ascii=False, separators=(",", ":"))
            total["escritos" if gravar_se_mudou(destino / f"{nome}.json", texto) else "iguais"] += 1
    linhas = [CABECALHO]
    linhas += sorted(linha_filme(f) for f in filmes)
    linhas += sorted(linha_serie(s) for s in series)
    total["escritos" if gravar_se_mudou(data / "indice.tsv", "\n".join(linhas) + "\n") else "iguais"] += 1
    return total


def main() -> int:
    try:
        r = empacotar(common.get_project_root() / "data")
    except RuntimeError as e:
        print(f"[ERRO] {e}")
        return 1
    print(f"[OK] Arquivos leves: {r['escritos']} mudaram, {r['iguais']} iguais.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
