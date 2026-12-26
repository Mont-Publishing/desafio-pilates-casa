"""Banco do kit: Supabase em produção (um projeto por oferta), arquivos em .dados/ nos testes.

Tabelas: kit_pedidos (checkout e loja do app), kit_clientes e kit_compras (app de membros).
Toda linha guarda o slug da oferta na coluna "oferta", e toda consulta filtra por ela.
"""
import json
import os
import secrets
import threading
import urllib.parse
import uuid
from datetime import datetime, timezone

from . import config
from .http import requisitar

PADROES = {
    "kit_pedidos": {"token": None, "status": "aguardando_pagamento", "origem": "checkout", "cliente_id": None,
                    "email_enviado": False, "meta_enviado": False, "parceiro_pix": False, "parceiro_pago": False,
                    "utmify_pago": False},
    "kit_clientes": {"link_enviado_em": None},
    "kit_compras": {},
}
BUCKET = "kit-midia"


def agora_iso():
    return datetime.now(timezone.utc).isoformat()


class Supabase:
    def __init__(self, url, chave, tabela):
        self.url, self.tabela = url, tabela
        self.base = f"{url}/rest/v1/{tabela}"
        # Chave nova (sb_secret_...) vai só no apikey; a antiga service_role (JWT) também no Authorization.
        self.auth = {"apikey": chave, **({"Authorization": f"Bearer {chave}"} if chave.startswith("eyJ") else {})}
        self.cab = {**self.auth, "Content-Type": "application/json", "Prefer": "return=representation"}

    @staticmethod
    def _filtro(filtros):
        return "&".join(f"{k}={urllib.parse.quote(str(v), safe='.,()')}" for k, v in filtros.items())

    def _ok(self, acao, st, corpo):
        if st >= 300:
            raise RuntimeError(f"Supabase {acao} {self.tabela} {st}: {corpo}")
        return corpo

    def criar(self, dados, ignorar_repetido=None):
        """ignorar_repetido='col1,col2': não falha se já existir linha com a mesma chave única."""
        url, cab = self.base, self.cab
        if ignorar_repetido:
            url += f"?on_conflict={ignorar_repetido}"
            cab = {**cab, "Prefer": "return=representation,resolution=ignore-duplicates"}
        corpo = self._ok("criar", *requisitar("POST", url, cab, {"oferta": config.SLUG, **dados}))
        return corpo[0] if corpo else None

    def obter(self, campo, valor):
        filtros = {campo: f"eq.{valor}", "oferta": f"eq.{config.SLUG}"}
        corpo = self._ok("obter", *requisitar("GET", f"{self.base}?select=*&{self._filtro(filtros)}&limit=1", self.cab))
        return corpo[0] if corpo else None

    def listar(self, filtros=None, limite=20, ordem="criado_em.asc"):
        """Linhas desta oferta que batem com os filtros (operadores PostgREST: eq, neq, lt, gt, is)."""
        f = {"oferta": f"eq.{config.SLUG}", **(filtros or {})}
        url = f"{self.base}?select=*&{self._filtro(f)}&order={ordem}&limit={int(limite)}"
        return self._ok("listar", *requisitar("GET", url, self.cab)) or []

    def atualizar(self, id_, dados, condicoes=None):
        filtros = {"id": f"eq.{id_}", "oferta": f"eq.{config.SLUG}"}
        filtros.update(condicoes or {})
        corpo = self._ok("atualizar", *requisitar("PATCH", f"{self.base}?{self._filtro(filtros)}", self.cab, dados))
        return corpo[0] if corpo else None

    def url_assinada(self, caminho, segundos=3600):
        """Link temporário para um arquivo do bucket privado kit-midia (áudios, vídeos e PDFs grandes)."""
        st, corpo = requisitar("POST", f"{self.url}/storage/v1/object/sign/{BUCKET}/{urllib.parse.quote(caminho)}",
                               {**self.auth, "Content-Type": "application/json"}, {"expiresIn": segundos})
        if st >= 300 or not isinstance(corpo, dict) or not corpo.get("signedURL"):
            print(f"[storage] {caminho} {st}: {corpo}")
            return None
        return f"{self.url}/storage/v1{corpo['signedURL']}"


class Local:
    """Arquivos .dados/<tabela>.json, só para testar no computador."""
    _trava = threading.Lock()

    def __init__(self, tabela):
        os.makedirs(config.PASTA_DADOS, exist_ok=True)
        self.tabela = tabela
        nome = "pedidos" if tabela == "kit_pedidos" else tabela.replace("kit_", "")
        self.arquivo = os.path.join(config.PASTA_DADOS, f"{nome}.json")

    def _ler(self):
        try:
            with open(self.arquivo, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {}

    def _gravar(self, db):
        with open(self.arquivo, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=1)

    def criar(self, dados, ignorar_repetido=None):
        with self._trava:
            db = self._ler()
            if ignorar_repetido:
                chaves = ignorar_repetido.split(",")
                for p in db.values():
                    if p.get("oferta") == config.SLUG and all(str(p.get(c)) == str(dados.get(c)) for c in chaves):
                        return None
            linha = {"id": str(uuid.uuid4()), **PADROES.get(self.tabela, {}), "oferta": config.SLUG, "criado_em": agora_iso()}
            if self.tabela == "kit_pedidos":  # no Supabase é uma coluna identity (1, 2, 3...)
                linha["numero"] = 1 + max((int(x.get("numero") or 0) for x in db.values()), default=0)
            linha.update(dados)
            db[linha["id"]] = linha
            self._gravar(db)
            return dict(linha)

    def obter(self, campo, valor):
        with self._trava:
            for p in self._ler().values():
                if str(p.get(campo)) == str(valor) and p.get("oferta") == config.SLUG:
                    return dict(p)
        return None

    @staticmethod
    def _bate(linha, condicoes):
        for campo, cond in (condicoes or {}).items():
            op, _, val = cond.partition(".")
            atual = linha.get(campo)
            atual_s = str(atual).lower() if isinstance(atual, bool) else ("null" if atual is None else str(atual))
            if (op == "eq" and atual_s != val) or (op == "neq" and atual_s == val) or (op == "is" and atual_s != val):
                return False
            if op in ("lt", "gt") and (atual is None or (atual_s >= val if op == "lt" else atual_s <= val)):
                return False
        return True

    def listar(self, filtros=None, limite=20, ordem="criado_em.asc"):
        campo, _, sentido = ordem.partition(".")
        with self._trava:
            linhas = [dict(p) for p in self._ler().values() if p.get("oferta") == config.SLUG and self._bate(p, filtros)]
        return sorted(linhas, key=lambda p: str(p.get(campo) or ""), reverse=sentido == "desc")[:limite]

    def atualizar(self, id_, dados, condicoes=None):
        with self._trava:
            db = self._ler()
            linha = db.get(id_)
            if not linha or linha.get("oferta") != config.SLUG or not self._bate(linha, condicoes):
                return None
            linha.update(dados)
            self._gravar(db)
            return dict(linha)

    def url_assinada(self, caminho, segundos=3600):
        return None  # no computador não há bucket; use "arquivo" (pasta entregas/) ou "url" nos testes


_instancias = {}


def banco(tabela="kit_pedidos"):
    if tabela not in _instancias:
        if config.SUPABASE_URL and config.SUPABASE_KEY:
            _instancias[tabela] = Supabase(config.SUPABASE_URL, config.SUPABASE_KEY, tabela)
        else:
            config.exigir("Supabase (SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY)", False)
            _instancias[tabela] = Local(tabela)
    return _instancias[tabela]


def novo_ref():
    return secrets.token_urlsafe(18)
