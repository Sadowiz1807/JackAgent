from html.parser import HTMLParser
import http.client
from urllib.parse import urlencode, urlsplit, parse_qs, urljoin
from resources._web import fetch
from resources._support import failure, success


class Results(HTMLParser):
    def __init__(self):
        super().__init__(); self.items=[]; self.current=None
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag=='a' and 'result__a' in attrs.get('class','').split():
            url=urljoin('https://html.duckduckgo.com',attrs.get('href',''))
            parsed=urlsplit(url)
            if parsed.hostname in {'duckduckgo.com','html.duckduckgo.com'}:
                url=parse_qs(parsed.query).get('uddg',[url])[0]
            if urlsplit(url).scheme in {'http','https'}:
                self.current={'url':url,'title':''}
    def handle_data(self,data):
        if self.current is not None:self.current['title']+=data
    def handle_endtag(self,tag):
        if tag=='a' and self.current is not None:
            self.items.append(self.current);self.current=None


def run(arguments, context):
    try:
        url='https://html.duckduckgo.com/html/?'+urlencode({'q':arguments['query']})
        html,_,count,_,_=fetch(url,context)
        parser=Results();parser.feed(html)
        if not parser.items:return failure('search parse returned no verified results')
        return success({'results':parser.items[:arguments.get('limit',3)],'bytes':count})
    except (OSError,ValueError,http.client.HTTPException) as exc:return failure(str(exc))
