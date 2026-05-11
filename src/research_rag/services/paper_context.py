"""Paper Context Service - PDF extraction and paper profile management."""
import io
from typing import Optional

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None


MAX_UPLOAD_MB = 20
MAX_EXTRACTED_CHARS = 300_000


def extract_pdf_text_from_upload(file_bytes: bytes, filename: str = "") -> str:
    """
    Extract text from uploaded PDF file bytes.
    
    Args:
        file_bytes: PDF file content as bytes
        filename: Original filename for validation
    
    Returns:
        Extracted and normalized PDF text
        
    Raises:
        ValueError: If file is not valid PDF or exceeds size limit
    """
    if not file_bytes:
        raise ValueError("Empty file")
    
    # Check file size
    file_size_mb = len(file_bytes) / (1024 * 1024)
    if file_size_mb > MAX_UPLOAD_MB:
        raise ValueError(f"File size {file_size_mb:.1f}MB exceeds limit of {MAX_UPLOAD_MB}MB")
    
    # Check for PDF magic number
    if not file_bytes.startswith(b"%PDF"):
        raise ValueError("File is not a valid PDF")
    
    # Extract using pypdf if available
    if PdfReader is None:
        raise RuntimeError("pypdf library not available. Install with: pip install pypdf")
    
    try:
        pdf_file = io.BytesIO(file_bytes)
        reader = PdfReader(pdf_file)
        
        # Extract text from all pages
        text_parts = []
        for page_num, page in enumerate(reader.pages):
            try:
                text = page.extract_text() or ""
                if text.strip():
                    text_parts.append(text)
            except Exception as e:
                # Skip pages that fail to extract
                print(f"Warning: Failed to extract page {page_num}: {e}")
                continue
        
        extracted_text = "\n".join(text_parts)
        
        # Normalize whitespace
        lines = extracted_text.split("\n")
        normalized_lines = []
        for line in lines:
            normalized = " ".join(line.split())
            if normalized:
                normalized_lines.append(normalized)
        
        normalized_text = "\n".join(normalized_lines)
        
        # Truncate if too large
        if len(normalized_text) > MAX_EXTRACTED_CHARS:
            normalized_text = normalized_text[:MAX_EXTRACTED_CHARS]
            normalized_text += "\n[... text truncated ...]"
        
        return normalized_text
    
    except Exception as e:
        raise ValueError(f"Failed to extract PDF text: {str(e)}")


def validate_pdf_file(file_bytes: bytes, filename: str) -> tuple[bool, str]:
    """
    Validate PDF file before processing.
    
    Args:
        file_bytes: File content
        filename: Filename for extension check
    
    Returns:
        Tuple of (is_valid, error_message)
    """
    if not filename.lower().endswith(".pdf"):
        return False, "Only PDF files are allowed"
    
    if not file_bytes:
        return False, "Empty file"
    
    if not file_bytes.startswith(b"%PDF"):
        return False, "File is not a valid PDF"
    
    file_size_mb = len(file_bytes) / (1024 * 1024)
    if file_size_mb > MAX_UPLOAD_MB:
        return False, f"File exceeds {MAX_UPLOAD_MB}MB limit"
    
    return True, ""


def build_llm_paper_context(full_text: str, max_chars: int = 30000) -> str:
    if not (full_text or "").strip():
        return ""
    lower = full_text.lower()
    sections: dict[str, str] = {}

    def grab(label: str, *needles: str) -> None:
        for n in needles:
            idx = lower.find(n)
            if idx >= 0:
                chunk = full_text[idx : idx + 8000]
                sections[label] = chunk
                return

    grab("abstract", "abstract", "summary")
    grab("introduction", "introduction", "1. introduction", "i. introduction")
    grab("method", "methodology", "methods", "approach", "model")
    grab("experiments", "experiments", "evaluation", "results", "empirical")
    grab("limitations", "limitations", "limitation", "discussion")
    grab("conclusion", "conclusion", "conclusions", "future work")

    parts = []
    for name in ["abstract", "introduction", "method", "experiments", "limitations", "conclusion"]:
        if name in sections:
            parts.append(f"## {name}\n{sections[name][:5000]}")

    context = "\n\n".join(parts)
    if len(context) < 3000:
        context = full_text[:max_chars]
    return context[:max_chars]
