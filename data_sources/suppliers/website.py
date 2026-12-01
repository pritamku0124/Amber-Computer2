"""Supplier / dealer product pages: specs (lower trust than the manufacturer) plus any listed price.

The fetching, section cutting and price logic are shared with manufacturer pages (web_page.py).
"""
from agents.shared.schemas import SourceType

from ..base import SourceQuery
from ..web_page import WebPageAdapter


class SupplierWebsiteAdapter(WebPageAdapter):
    name = "supplier_website"
    source_type = SourceType.SUPPLIER_WEBSITE

    def urls_for(self, query: SourceQuery) -> list[str]:
        return query.supplier_urls
