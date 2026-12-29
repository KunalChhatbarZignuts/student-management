"""Database persistence operations for Fees, Installments, Payments, and Webhooks."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.fees.models import (
    FeeComponent,
    FeeInstallment,
    FeePayment,
    FeeStructure,
    PaymentTransaction,
    PaymentWebhookEvent,
    StudentFeeAdjustment,
    StudentFeeAssignment,
)
from app.modules.parents.models import Parent, ParentStudentLink
from app.modules.students.models import Student


class FeeRepository:
    """Repository encapsulating Fee, Payment, and Webhook queries."""

    @staticmethod
    def get_component(db: Session, component_id: uuid.UUID) -> FeeComponent | None:
        return db.get(FeeComponent, component_id)

    @staticmethod
    def get_structure(db: Session, structure_id: uuid.UUID) -> FeeStructure | None:
        return db.get(FeeStructure, structure_id)

    @staticmethod
    def get_assignment(db: Session, assignment_id: uuid.UUID) -> StudentFeeAssignment | None:
        return db.get(StudentFeeAssignment, assignment_id)

    @staticmethod
    def get_installment(db: Session, installment_id: uuid.UUID) -> FeeInstallment | None:
        return db.get(FeeInstallment, installment_id)

    @staticmethod
    def get_adjustment(db: Session, adjustment_id: uuid.UUID) -> StudentFeeAdjustment | None:
        return db.get(StudentFeeAdjustment, adjustment_id)

    @staticmethod
    def get_transaction_by_order(db: Session, gateway_order_id: str) -> PaymentTransaction | None:
        return db.execute(
            select(PaymentTransaction).where(PaymentTransaction.gateway_order_id == gateway_order_id)
        ).scalar_one_or_none()

    @staticmethod
    def get_payment_by_receipt(db: Session, receipt_number: str) -> FeePayment | None:
        return db.execute(
            select(FeePayment).where(FeePayment.receipt_number == receipt_number)
        ).scalar_one_or_none()

    @staticmethod
    def get_webhook_event(db: Session, event_id: str) -> PaymentWebhookEvent | None:
        return db.execute(
            select(PaymentWebhookEvent).where(PaymentWebhookEvent.event_id == event_id)
        ).scalar_one_or_none()

    @staticmethod
    def get_student_by_user(db: Session, user_id: uuid.UUID) -> Student | None:
        return db.execute(select(Student).where(Student.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def get_parent_by_user(db: Session, user_id: uuid.UUID) -> Parent | None:
        return db.execute(select(Parent).where(Parent.user_id == user_id)).scalar_one_or_none()

    @staticmethod
    def has_parent_student_link(db: Session, parent_id: uuid.UUID, student_id: uuid.UUID) -> bool:
        return (
            db.execute(
                select(ParentStudentLink).where(
                    ParentStudentLink.parent_id == parent_id,
                    ParentStudentLink.student_id == student_id,
                )
            ).scalar_one_or_none()
            is not None
        )
