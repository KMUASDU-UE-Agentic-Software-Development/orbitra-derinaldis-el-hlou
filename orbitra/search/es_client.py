"""es_client.py — the Elasticsearch connection (PROVIDED).

Production rules: least-privilege credentials (your team role, or an API key), TLS verified
against the cluster CA (never verify_certs=False), explicit timeout and bounded retries,
client major version = server major version (elasticsearch>=9,<10).
"""

from __future__ import annotations

from .settings import Settings


def make_es(settings: Settings):
    from elasticsearch import Elasticsearch

    kwargs: dict = {"request_timeout": 10, "retry_on_timeout": True, "max_retries": 3}
    if settings.es_ca_certs:
        kwargs["ca_certs"] = settings.es_ca_certs
    if settings.es_api_key:
        kwargs["api_key"] = settings.es_api_key
    elif settings.es_username:
        kwargs["basic_auth"] = (settings.es_username, settings.es_password)
    return Elasticsearch(settings.es_url, **kwargs)


def cluster_info(es) -> dict:
    info = es.info()
    return {"cluster": info["cluster_name"], "version": info["version"]["number"]}
