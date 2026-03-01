from __future__ import annotations

import requests
from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware  # ← IMPORTANTE
from pydantic import BaseModel, field_validator
from typing import List, Optional, Dict, Any
import uvicorn
import logging
from collections import defaultdict

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Rastreio de Emendas Parlamentares",
    description="API para rastrear emendas parlamentares usando dados do Portal da Transparência + Câmara.",
    version="1.0.14"  # Com CORS habilitado
)

# =======================
# HABILITA CORS
# =======================
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8080",     # Seu frontend
        "http://127.0.0.1:8080",     # Alternativa
        "*"                           # Ou permita todas (para desenvolvimento apenas)
    ],
    allow_credentials=True,
    allow_methods=["*"],              # Permite GET, POST, PUT, etc.
    allow_headers=["*"],              # Permite todos os headers
)

PORTAL_BASE_URL = "https://api.portaldatransparencia.gov.br/api-de-dados"
CAMARA_BASE_URL = "https://dadosabertos.camara.leg.br/api/v2"

HEADERS_PORTAL = {
    "chave-api-dados": "d922255ca08a8f4bac46138294a3217f"
}

# Modelos (mantidos iguais)
class Emenda(BaseModel):
    codigoEmenda: str
    ano: int
    tipoEmenda: str
    autor: str
    nomeAutor: str
    numeroEmenda: str
    localidadeDoGasto: str
    funcao: str
    subfuncao: str
    valorEmpenhado: float = 0.0
    valorLiquidado: float = 0.0
    valorPago: float = 0.0
    valorRestoInscrito: float = 0.0
    valorRestoCancelado: float = 0.0
    valorRestoPago: float = 0.0

    @field_validator(
        "valorEmpenhado", "valorLiquidado", "valorPago",
        "valorRestoInscrito", "valorRestoCancelado", "valorRestoPago",
        mode="before"
    )
    def parse_valor_portal(cls, v):
        if isinstance(v, str):
            v = v.replace(".", "").replace(",", ".")
        try:
            return float(v)
        except:
            return 0.0


class FavorecidoFinal(BaseModel):
    codigoFavorecidoFinal: str
    nomeFavorecidoFinal: str
    tipoFavorecidoFinal: str
    valorFinal: Optional[float] = 0.0
    ufFavorecidoFinal: str
    municipioFavorecidoFinal: str

    @field_validator("valorFinal", mode="before")
    def parse_valor(cls, v):
        try:
            return float(v)
        except:
            return 0.0


class DeputadoSimples(BaseModel):
    id: int
    uri: str
    nome: str
    partido: Optional[str] = None
    siglaUf: Optional[str] = None
    urlFoto: Optional[str] = None


class EmendaResumo(BaseModel):
    codigo: str
    ano: int
    tipo: str
    numero: str
    funcao: str
    subfuncao: str
    localidade: str
    valor_empenhado: float
    valor_liquidado: float
    valor_pago: float
    valor_final: float
    valor_resto_inscrito: float
    valor_resto_cancelado: float
    valor_resto_pago: float
    status_execucao: str
    favorecidos: List[Dict[str, Any]]


class TotaisParlamentar(BaseModel):
    parlamentar: str
    total_empenhado: float
    total_liquidado: float
    total_pago: float
    total_resto_pago: float
    quantidade_emendas: int


# Helpers (mantidos iguais)
def fetch_portal(endpoint: str, params: Optional[dict] = None) -> Any:
    try:
        resp = requests.get(
            f"{PORTAL_BASE_URL}/{endpoint}",
            headers=HEADERS_PORTAL,
            params=params,
            timeout=20
        )
        resp.raise_for_status()
        data = resp.json()
        if not data:
            return []
        return data
    except Exception as e:
        logger.error(f"Erro Portal Transparência: {e}")
        raise HTTPException(502, "Erro ao consultar Portal da Transparência")


def fetch_camara(endpoint: str, params: Optional[dict] = None) -> Any:
    try:
        resp = requests.get(
            f"{CAMARA_BASE_URL}/{endpoint}",
            params=params,
            timeout=20
        )
        resp.raise_for_status()
        return resp.json().get("dados", [])
    except Exception as e:
        logger.error(f"Erro Câmara: {e}")
        raise HTTPException(502, "Erro ao consultar Câmara dos Deputados")


def consolidar_favorecidos(favs: List[FavorecidoFinal]) -> List[Dict[str, Any]]:
    agrupado = defaultdict(lambda: {
        "codigoFavorecidoFinal": None,
        "nomeFavorecidoFinal": None,
        "tipoFavorecidoFinal": None,
        "ufFavorecidoFinal": None,
        "municipioFavorecidoFinal": None,
        "valorFinal": 0.0
    })

    for fav in favs:
        key = fav.codigoFavorecidoFinal
        reg = agrupado[key]
        reg["codigoFavorecidoFinal"] = fav.codigoFavorecidoFinal
        reg["nomeFavorecidoFinal"] = fav.nomeFavorecidoFinal or reg["nomeFavorecidoFinal"]
        reg["tipoFavorecidoFinal"] = fav.tipoFavorecidoFinal or reg["tipoFavorecidoFinal"]
        reg["ufFavorecidoFinal"] = fav.ufFavorecidoFinal or reg["ufFavorecidoFinal"]
        reg["municipioFavorecidoFinal"] = fav.municipioFavorecidoFinal or reg["municipioFavorecidoFinal"]
        reg["valorFinal"] += fav.valorFinal or 0.0

    return list(agrupado.values())


# Endpoints
@app.get("/buscar-parlamentares", response_model=List[DeputadoSimples])
def buscar_parlamentares(
    nome: str = Query(..., min_length=3),
    itens: int = Query(10, ge=1, le=50)
):
    params = {
        "nome": nome.strip(),
        "itens": itens,
        "ordem": "ASC",
        "ordenarPor": "nome"
    }

    dados = fetch_camara("deputados", params)
    if not dados:
        raise HTTPException(404, "Nenhum parlamentar encontrado")

    return [DeputadoSimples(**d) for d in dados]


@app.get("/emendas-por-parlamentar", response_model=Dict[str, Any])
def emendas_por_parlamentar(
    nome_parlamentar: str = Query(...),
    ano: Optional[int] = Query(None),
    pagina: int = Query(1, ge=1),
    itens_por_pagina: int = Query(10, ge=1, le=50)
):
    params = {
        "nomeAutor": nome_parlamentar.upper().strip(),
        "pagina": pagina,
        "itens": itens_por_pagina
    }
    if ano:
        params["ano"] = ano

    emendas_raw = fetch_portal("emendas", params)
    if not emendas_raw:
        raise HTTPException(404, "Nenhuma emenda encontrada")

    total_empenhado = 0.0
    total_liquidado = 0.0
    total_pago = 0.0
    total_resto_pago = 0.0
    emendas_resultado = []

    for er in emendas_raw:
        emenda = Emenda(**er)
        total_empenhado += emenda.valorEmpenhado
        total_liquidado += emenda.valorLiquidado
        total_pago += emenda.valorPago
        total_resto_pago += emenda.valorRestoPago

        docs_data = fetch_portal(f"emendas/documentos/{emenda.codigoEmenda}")
        docs_pagamento = [
            d for d in docs_data
            if isinstance(d, dict) and d.get("fase") == "Pagamento"
        ]

        favorecidos_raw = []
        for doc in docs_pagamento:
            favs = fetch_portal(
                "despesas/favorecidos-finais-por-documento",
                {"codigoDocumento": doc["codigoDocumento"]}
            )

            if isinstance(favs, list):
                for f in favs:
                    try:
                        favorecidos_raw.append(FavorecidoFinal(**f))
                    except:
                        pass

        favorecidos_consolidados = consolidar_favorecidos(favorecidos_raw)

        status = "PAGA" if emenda.valorPago > 0 else "NÃO_PAGA"

        emendas_resultado.append({
            "codigo": emenda.codigoEmenda,
            "ano": emenda.ano,
            "tipo": emenda.tipoEmenda,
            "numero": emenda.numeroEmenda,
            "funcao": emenda.funcao,
            "subfuncao": emenda.subfuncao,
            "localidade": emenda.localidadeDoGasto,
            "valor_empenhado": emenda.valorEmpenhado,
            "valor_liquidado": emenda.valorLiquidado,
            "valor_pago": emenda.valorPago,
            "valor_final": emenda.valorPago,
            "valor_resto_inscrito": emenda.valorRestoInscrito,
            "valor_resto_cancelado": emenda.valorRestoCancelado,
            "valor_resto_pago": emenda.valorRestoPago,
            "status_execucao": status,
            "favorecidos": favorecidos_consolidados
        })

    totais = TotaisParlamentar(
        parlamentar=nome_parlamentar,
        total_empenhado=total_empenhado,
        total_liquidado=total_liquidado,
        total_pago=total_pago,
        total_resto_pago=total_resto_pago,
        quantidade_emendas=len(emendas_resultado)
    )

    return {
        "parlamentar": nome_parlamentar,
        "totais": totais.dict(),
        "emendas": emendas_resultado
    }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)