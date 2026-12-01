"""Official manufacturer product pages, from URLs the user supplies.

We don't crawl manufacturer sites. The user (or a web-search lead) supplies the
product page URL; we fetch it politely through SafeFetcher.
"""
from agents.shared.schemas import SourceType

from ..base import SourceQuery
from ..web_page import WebPageAdapter


class ManufacturerWebsiteAdapter(WebPageAdapter):
    name = "manufacturer_website"
    source_type = SourceType.MANUFACTURER_WEBSITE

    def urls_for(self, query: SourceQuery) -> list[str]:
        return query.manufacturer_urls
