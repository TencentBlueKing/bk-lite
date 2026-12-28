import copy
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from langchain_community.document_loaders import RecursiveUrlLoader
from langchain_community.document_transformers import BeautifulSoupTransformer
from langchain_core.documents import Document

from apps.core.logger import opspilot_logger as logger
from apps.core.utils.safe_requests import SafeRequestsError, safe_get
from apps.core.utils.ssrf_validator import SSRFError, SSRFValidator
from apps.opspilot.metis.llm.loader.embedded_image import log_load_failure, recognize_image


class WebSiteLoader:
    def __init__(self, url, max_depth, ocr):
        """
        Args:
            url: 起始URL
            max_depth: 最大爬取深度
            ocr: OCR客户端实例（如OlmOcr）
        """
        self.url = url
        self.max_depth = max_depth
        self.ocr = ocr

    def load(self) -> List[Document]:
        # SSRF 防护：验证起始 URL
        validated_url = SSRFValidator.validate(self.url)

        # 加载网页文本内容。
        # prevent_outside=True（显式声明）：递归抓取只跟随起始 URL 子路径内的链接，
        # 公网页面里嵌入的内网/跨域链接不会被抓取，缓解递归爬取 SSRF（BL-NEW-003）。
        # 注意：对「起始域内的页面再 302 跳到内网」这类场景，完整防护仍需在部署侧叠加
        # 出站代理 / 网络 ACL（见修复建议）。
        loader = RecursiveUrlLoader(
            validated_url,
            max_depth=self.max_depth,
            prevent_outside=True,
        )
        web_docs = loader.load()

        transformer = BeautifulSoupTransformer()
        text_docs = transformer.transform_documents(copy.deepcopy(web_docs))

        # 如果启用OCR，提取并识别图片
        image_docs = []
        if self.ocr is not None:
            image_docs = self._extract_images_from_pages(web_docs)

        # 合并文本文档和图片文档
        all_docs = text_docs + image_docs

        logger.info("event=document_loaded source=web text_count=%s image_count=%s", len(text_docs), len(image_docs))
        return all_docs

    def _extract_images_from_pages(self, web_docs: List[Document]) -> List[Document]:
        """从网页文档中提取图片并使用OCR识别

        Args:
            web_docs: 原始HTML文档列表

        Returns:
            图片文档列表
        """
        image_docs = []

        for doc in web_docs:
            page_url = doc.metadata.get("source", self.url)
            html_content = doc.page_content

            # 解析HTML，提取图片
            try:
                soup = BeautifulSoup(html_content, "html.parser")
                img_tags = soup.find_all("img")

                logger.debug("event=web_images_detected count=%s", len(img_tags))

                for idx, img_tag in enumerate(img_tags, 1):
                    img_doc = self._process_image_tag(img_tag, page_url, idx)
                    if img_doc:
                        image_docs.append(img_doc)

            except Exception as e:
                log_load_failure("web", "parse_html", e)

        return image_docs

    def _process_image_tag(self, img_tag, page_url: str, img_index: int) -> Optional[Document]:
        """处理单个图片标签，下载图片并使用OCR识别

        Args:
            img_tag: BeautifulSoup的img标签对象
            page_url: 图片所在页面的URL
            img_index: 图片在页面中的索引

        Returns:
            图片Document对象，失败返回None
        """
        try:
            # 获取图片URL
            img_src = img_tag.get("src")
            if not img_src:
                return None

            # 处理相对URL
            img_url = urljoin(page_url, img_src)

            # 过滤掉data URL和无效URL
            if img_url.startswith("data:") or not self._is_valid_image_url(img_url):
                logger.debug("event=web_image_invalid_url item=%s", img_index)
                return None

            # 下载图片
            image_data = self._download_image(img_url)
            if not image_data:
                return None

            img_alt = img_tag.get("alt", "")
            img_title = img_tag.get("title", "")
            ocr_result, image_base64 = recognize_image(self.ocr, image_data, allow_base64=True)

            # 准备文档内容
            page_content = f"图片来源: {page_url}\n"
            if img_alt:
                page_content += f"图片描述(alt): {img_alt}\n"
            if img_title:
                page_content += f"图片标题(title): {img_title}\n"
            page_content += f"图片OCR识别内容:\n{ocr_result}"

            return Document(page_content, metadata={"format": "image", "page": img_index, "image_base64": image_base64})
        except Exception as exc:
            log_load_failure("web", "image", exc, img_index)
            return None

    @staticmethod
    def _is_valid_image_url(url: str) -> bool:
        """检查是否为有效的图片URL"""
        try:
            parsed = urlparse(url)
            # 检查是否有scheme和netloc
            if not parsed.scheme or not parsed.netloc:
                return False
            return True
        except Exception:
            return False

    @staticmethod
    def _download_image(img_url: str, timeout: int = 10, max_size: int = 10 * 1024 * 1024) -> Optional[bytes]:
        """下载图片

        Args:
            img_url: 图片URL
            timeout: 超时时间（秒）
            max_size: 最大文件大小（字节），默认10MB

        Returns:
            图片二进制数据，失败返回None
        """
        try:
            # SSRF 防护：经统一安全客户端下载，禁用自动重定向并对每一跳 Location
            # 做 SSRF 校验，杜绝「公网图片 URL 302 跳内网/云元数据」的绕过（BL-NEW-003）。
            response = safe_get(img_url, timeout=timeout, allow_redirects=True)

            if response.status_code != 200:
                logger.warning("event=web_image_http_error status=%s", response.status_code)
                return None

            # 检查内容类型
            content_type = response.headers.get("content-type", "")
            if not content_type.startswith("image/"):
                logger.warning("event=web_image_rejected reason=invalid_content_type")
                return None

            # 检查文件大小
            content = response.content
            if len(content) > max_size:
                logger.warning("event=web_image_too_large size=%s limit=%s", len(content), max_size)
                return None

            return content

        except (SSRFError, SafeRequestsError) as e:
            # 被 SSRF 校验拦截或请求失败：跳过该图片，不影响整体加载
            logger.warning("event=web_image_unavailable error_type=%s", type(e).__name__)
            return None
        except Exception as e:
            log_load_failure("web", "download_image", e)
            return None
