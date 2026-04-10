# API REST de cadastro de clientes com FastAPI e MongoDB.  # Descrição geral do módulo.
# Variável de ambiente: MONGO_URI (arquivo .env).  # Onde fica a string de conexão com o banco.

import os  # Acesso a variáveis de ambiente (ex.: MONGO_URI após load_dotenv).
from contextlib import asynccontextmanager  # Decorator para gerenciar ciclo de vida do app (startup/shutdown).
from typing import Annotated, Optional  # Annotated para Depends; Optional para tipos que podem ser None.

from bson.errors import InvalidId  # Exceção quando a string não é um ObjectId válido.
from bson.objectid import ObjectId  # Tipo do _id nativo do MongoDB.
from dotenv import load_dotenv  # Carrega chaves do arquivo .env para os.environ.
from fastapi import Depends, FastAPI, HTTPException, status  # Framework web, injeção de dependência e erros HTTP.
from pydantic import BaseModel, Field  # Modelos de validação de JSON e regras nos campos.
from pymongo import MongoClient  # Cliente de conexão com o servidor MongoDB.
from pymongo.collection import Collection  # Tipo da coleção usada nas anotações.

DB_NAME = "sistema_clientes"  # Nome do database dentro do cluster MongoDB.
COLLECTION_NAME = "clientes"  # Nome da coleção onde cada documento é um cliente.

_collection: Optional[Collection] = None  # Referência singleton à coleção; None até a primeira conexão.


def get_collection() -> Collection:  # Retorna sempre a mesma coleção, criando-a na primeira chamada.
    global _collection  # Permite atribuir a variável de módulo _collection dentro da função.
    if _collection is None:  # Só conecta na primeira vez (evita um novo MongoClient por requisição).
        load_dotenv()  # Lê o arquivo .env e preenche variáveis como MONGO_URI.
        uri = os.environ.get("MONGO_URI")  # Obtém a URI; pode ser None se não estiver definida.
        if not uri or not uri.strip():  # Falha se estiver ausente ou só com espaços.
            raise RuntimeError("Defina MONGO_URI no arquivo .env.")  # Erro explícito na subida da API.
        client = MongoClient(uri)  # Instância do cliente PyMongo apontando para o cluster.
        _collection = client[DB_NAME][COLLECTION_NAME]  # Seleciona DB e coleção e guarda em cache.
    return _collection  # Devolve a coleção já inicializada para as rotas usarem.


class ClienteCreate(BaseModel):  # Esquema do JSON no POST /clientes (criação).

    nome: str = Field(min_length=1)  # Nome obrigatório; mínimo 1 caractere após validação Pydantic.
    email: str = Field(min_length=1)  # Email obrigatório; não aceita string vazia.
    idade: int  # Idade como número inteiro (validação automática se vier string numérica no JSON).


class ClienteUpdate(BaseModel):  # Esquema do JSON no PATCH /clientes/{id} (todos os campos opcionais).

    nome: Optional[str] = Field(None, min_length=1)  # Se enviado, não pode ser string vazia.
    email: Optional[str] = Field(None, min_length=1)  # Idem para email quando presente no body.
    idade: Optional[int] = None  # Se omitido no JSON, não entra em model_dump com exclude_unset.


class ClienteResponse(BaseModel):  # Formato padronizado de resposta com cliente serializado em JSON.

    id: str  # ObjectId convertido para string para o cliente da API.
    nome: str  # Nome armazenado no documento.
    email: str  # Email armazenado no documento.
    idade: int  # Idade armazenada no documento.


def parse_object_id(id_str: str) -> ObjectId:  # Converte o parâmetro de rota em ObjectId ou responde 400.
    try:  # Tenta interpretar a string como ObjectId hexadecimal de 24 caracteres.
        return ObjectId(id_str.strip())  # Remove espaços nas pontas e devolve o ObjectId.
    except InvalidId:  # Formato incompatível com ObjectId.
        raise HTTPException(  # FastAPI converte em resposta JSON com status HTTP.
            status_code=status.HTTP_400_BAD_REQUEST,  # Código 400 — requisição malformada (id inválido).
            detail="Id inválido.",  # Mensagem no corpo da resposta de erro.
        ) from None  # Evita encadear a exceção original InvalidId na resposta.


def doc_to_cliente(doc: dict) -> ClienteResponse:  # Mapeia documento MongoDB para o modelo de saída Pydantic.
    return ClienteResponse(  # Instancia o modelo que o FastAPI serializa para JSON.
        id=str(doc["_id"]),  # Converte ObjectId para string para o campo id na API.
        nome=doc["nome"],  # Lê o campo nome do documento.
        email=doc["email"],  # Lê o campo email do documento.
        idade=doc["idade"],  # Lê o campo idade do documento.
    )  # Fim da construção do ClienteResponse.


Col = Annotated[Collection, Depends(get_collection)]  # Atalho: parâmetro `col` recebe a coleção injetada.


@asynccontextmanager  # Transforma a função em context manager assíncrono para lifespan do FastAPI.
async def lifespan(app: FastAPI):  # Executa na subida e na descida do servidor (aqui só usa a subida).
    get_collection()  # Força conexão na inicialização; falha cedo se MONGO_URI estiver errada.
    yield  # Entrega o controle ao FastAPI para processar requisições até o encerramento.


app = FastAPI(title="Cadastro de clientes", lifespan=lifespan)  # Instância principal da API e ciclo de vida.


@app.post("/clientes", response_model=ClienteResponse, status_code=status.HTTP_201_CREATED)  # Rota de criação; 201 Created.
def criar_cliente(body: ClienteCreate, col: Col):  # body validado por Pydantic; col injetada por Depends.
    result = col.insert_one(  # Insere um documento na coleção clientes.
        {"nome": body.nome.strip(), "email": body.email.strip(), "idade": body.idade}  # Campos persistidos no MongoDB.
    )  # insert_one retorna InsertOneResult com inserted_id.
    doc = col.find_one({"_id": result.inserted_id})  # Busca o documento recém-inserido para devolver ao cliente.
    assert doc is not None  # Garantia lógica: após insert bem-sucedido o documento deve existir.
    return doc_to_cliente(doc)  # Resposta no formato ClienteResponse (inclui id gerado).


@app.get("/clientes", response_model=list[ClienteResponse])  # Lista todos; resposta é array de clientes.
def listar_clientes(col: Col):  # Sem path params; só depende da coleção.
    docs = list(col.find().sort("nome", 1))  # Cursor convertido em lista; ordena por nome ascendente (1).
    return [doc_to_cliente(d) for d in docs]  # Lista em compreensão: cada documento vira ClienteResponse.


@app.get("/clientes/{cliente_id}", response_model=ClienteResponse)  # Busca por id na URL.
def obter_cliente(cliente_id: str, col: Col):  # cliente_id é string do ObjectId.
    oid = parse_object_id(cliente_id)  # Valida formato; pode abortar com 400.
    doc = col.find_one({"_id": oid})  # Consulta por chave primária _id.
    if doc is None:  # Nenhum documento com esse id.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente não encontrado.")  # 404 Not Found.
    return doc_to_cliente(doc)  # 200 com o corpo do cliente.


@app.patch("/clientes/{cliente_id}", response_model=ClienteResponse)  # Atualização parcial (JSON pode ter só alguns campos).
def atualizar_cliente(cliente_id: str, body: ClienteUpdate, col: Col):  # body só com campos a alterar.
    oid = parse_object_id(cliente_id)  # Converte e valida o id da URL.
    if col.find_one({"_id": oid}) is None:  # Cliente precisa existir antes de atualizar.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente não encontrado.")  # 404.
    update: dict = {}  # Dicionário montado para o operador $set do MongoDB.
    data = body.model_dump(exclude_unset=True)  # Só chaves explicitamente enviadas no JSON (omitir ≠ null).
    if "nome" in data:  # Se o cliente enviou o campo nome no body.
        update["nome"] = data["nome"].strip()  # Atualiza nome com espaços removidos.
    if "email" in data:  # Se enviou email.
        update["email"] = data["email"].strip()  # Atualiza email com espaços removidos.
    if "idade" in data:  # Se enviou idade.
        update["idade"] = data["idade"]  # Atualiza idade (já validada como int pelo Pydantic).
    if not update:  # Nenhum campo para mudar (body vazio ou só campos omitidos).
        doc = col.find_one({"_id": oid})  # Lê o estado atual do documento.
        assert doc is not None  # Documento existe pois já validamos acima.
        return doc_to_cliente(doc)  # Devolve o cliente sem chamar update_one.
    col.update_one({"_id": oid}, {"$set": update})  # Aplica apenas os campos em update no documento.
    doc = col.find_one({"_id": oid})  # Lê o documento após a atualização.
    assert doc is not None  # Continua existindo após $set.
    return doc_to_cliente(doc)  # Resposta com dados atualizados.


@app.delete("/clientes/{cliente_id}", status_code=status.HTTP_204_NO_CONTENT)  # Sucesso sem corpo na resposta.
def excluir_cliente(cliente_id: str, col: Col):  # Remove um documento pelo _id.
    oid = parse_object_id(cliente_id)  # Valida o id da rota.
    result = col.delete_one({"_id": oid})  # Tenta apagar no máximo um documento.
    if result.deleted_count == 0:  # Nenhuma linha apagada — id inexistente.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente não encontrado.")  # 404.
    # Se deleted_count > 0, FastAPI retorna 204 No Content automaticamente (sem return).


if __name__ == "__main__":  # Bloco executado só quando o arquivo é rodado com `python main.py`.
    import uvicorn  # Servidor ASGI que hospeda a aplicação FastAPI.

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)  # app em main:app; todas as interfaces; porta 8000; reload em dev.
