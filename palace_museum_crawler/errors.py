class ImageLinkError(Exception):
    """图片链接获取失败异常。"""
    pass

class ArtifactIntroError(Exception):
    """文物简介获取失败异常。"""
    pass


class IncompleteCrawlError(RuntimeError):
    """The crawl stopped before completion because a safety limit was reached."""
    pass
