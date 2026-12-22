import docx
from langchain_core.documents import Document

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.loader.embedded_image import log_load_failure, recognize_image
from apps.opspilot.metis.ocr.base_ocr import BaseOCR


class DocLoader:
    def __init__(self, file_path: str, ocr: BaseOCR, mode: str = "full"):
        """
        mode: full, paragraph
        """

        self.file_path = file_path
        self.mode = mode
        self.ocr = ocr

    def load(self):
        try:
            document = docx.Document(self.file_path)
        except Exception as e:
            log_load_failure("docx", "open", e)
            return []

        paragraphs = document.paragraphs

        if self.mode == "full":
            docs = self.full_mode_parser(paragraphs)
        elif self.mode == "paragraph":
            docs = self.paragraph_mode_parse(paragraphs)
        else:
            logger.warning("event=document_mode_invalid source=%s", "docx")
            return []

        for table in document.tables:
            docs.append(Document(self.table_to_md(table), metadata={"format": "table"}))

        if self.ocr is not None:
            for index, rel in enumerate(document.part.rels.values(), 1):
                if "image" not in rel.target_ref:
                    continue
                image_data = rel.target_part.blob
                try:
                    text, encoded = recognize_image(self.ocr, image_data)
                    docs.append(Document(text, metadata={"format": "image", "image_base64": encoded}))
                except Exception as exc:
                    log_load_failure("docx", "image", exc, index)

        logger.info("event=document_loaded source=docx count=%s", len(docs))
        return docs

    def table_to_md(self, table):
        # Converts a docx table to markdown format
        md_table = []
        for row in table.rows:
            md_row = "| " + " | ".join(cell.text for cell in row.cells) + " |"
            md_table.append(md_row)
        return "\n".join(md_table)

    def paragraph_mode_parse(self, paragraphs):
        sections = []
        lines = []
        for paragraph in paragraphs:
            if any(heading in paragraph.style.name for heading in ("Heading", "标题")) and lines:
                sections.append(Document("\n".join(lines).strip()))
                lines = []
            lines.append(paragraph.text.strip())
        if lines:
            sections.append(Document("\n".join(lines).strip()))
        return sections

    def full_mode_parser(self, paragraphs):
        return [Document("".join(paragraph.text for paragraph in paragraphs))]
