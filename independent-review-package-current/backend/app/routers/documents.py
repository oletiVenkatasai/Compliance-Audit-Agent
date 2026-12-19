"""Document upload and PDF text extraction endpoints."""

import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import STORAGE_UPLOADS_DIR
from app.database import get_db
from app.models.document import Document, DocumentType
from app.models.document_page import DocumentPage
from app.schemas.compliance import DocumentUploadResponse
from app.services.pdf_service import extract_pdf_pages, sha256_stream

router = APIRouter(prefix="/documents", tags=["Documents"])


def persisted_document_pages(db: Session, document_id: int) -> list[dict]:
    """Load page evidence from MySQL; source-file availability is not required."""
    pages = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_number)
    ).all()
    return [
        {"page_number": page.page_number, "text": page.extracted_text}
        for page in pages
    ]


@router.post("/upload", response_model=DocumentUploadResponse)
def upload_document(
    file: UploadFile = File(...),
    doc_type: DocumentType = Form(...),
    is_demo_data: bool = Form(default=False),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF documents are accepted.")

    STORAGE_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    digest = sha256_stream(file.file)
    existing = db.scalar(select(Document).where(Document.sha256_hash == digest))
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail="This document has already been uploaded.",
        )

    safe_name = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{uuid4().hex}_{Path(file.filename).name}"
    destination = STORAGE_UPLOADS_DIR / safe_name
    try:
        with destination.open("wb") as output:
            shutil.copyfileobj(file.file, output)
        pages = extract_pdf_pages(destination)
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Unable to read PDF: {type(exc).__name__}") from exc

    document = Document(
        file_name=Path(file.filename).name,
        file_path=str(destination),
        sha256_hash=digest,
        doc_type=doc_type,
        page_count=len(pages),
        is_demo_data=is_demo_data,
    )
    db.add(document)
    db.flush()
    db.add_all(
        [
            DocumentPage(
                document_id=document.id,
                page_number=page["page_number"],
                extracted_text=page["text"],
            )
            for page in pages
        ]
    )
    db.commit()
    db.refresh(document)
    return DocumentUploadResponse(document=document, pages=pages)


@router.get("", response_model=list[DocumentUploadResponse])
def list_documents(db: Session = Depends(get_db)):
    documents = db.scalars(select(Document).order_by(Document.uploaded_at.desc())).all()
    return [
        DocumentUploadResponse(
            document=document,
            pages=persisted_document_pages(db, document.id),
        )
        for document in documents
    ]
