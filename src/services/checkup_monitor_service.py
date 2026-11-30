from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from .base import BaseService


class CheckupMonitorService(BaseService):
    """Monitor doctor visit recency and flag patients overdue for a checkup."""

    DEFAULT_MAX_INTERVAL_MINUTES: float = 2.0

    def __init__(self):
        super().__init__()
        self.max_interval_minutes: float = self.DEFAULT_MAX_INTERVAL_MINUTES

    def configure(self, config: Dict[str, Any]) -> None:
        """Override default checkup interval threshold from DT service config."""
        if not config:
            return
        if "max_interval_minutes" in config:
            self.max_interval_minutes = float(config["max_interval_minutes"])

    def execute(
        self,
        data: Dict,
        patient_id: Optional[str] = None,
        max_interval_minutes: Optional[float] = None,
        **kwargs,
    ) -> Dict:
        """
        Check whether patients in the Digital Twin are overdue for a doctor visit.

        Args:
            data: Dictionary containing the DT's digital_replicas list
            patient_id: Optional clinical profile.patient_id filter
            max_interval_minutes: Optional runtime override for the threshold (in minutes)
        """
        if not data or "digital_replicas" not in data:
            raise ValueError("Invalid data: missing digital replicas")

        threshold = (
            float(max_interval_minutes)
            if max_interval_minutes is not None
            else self.max_interval_minutes
        )

        patients = [
            dr for dr in data["digital_replicas"] if dr.get("type") == "patient"
        ]
        if patient_id:
            patients = [
                p
                for p in patients
                if p.get("profile", {}).get("patient_id") == patient_id.strip()
            ]

        if not patients:
            return {"error": f"No patient Digital Replicas found (filter: {patient_id})"}

        now = datetime.utcnow()
        reports: List[Dict[str, Any]] = []
        overdue_count = 0

        for patient in patients:
            profile = patient.get("profile", {})
            visits = patient.get("data", {}).get("doctor_visits", [])

            latest_visit = self._get_latest_visit(visits)

            if latest_visit is None:
                needs_checkup = True
                minutes_since_last = None
                last_visit_at = None
                last_doctor_id = None
                status = "overdue"
            else:
                last_ts = self._parse_timestamp(latest_visit.get("timestamp"))
                minutes_since_last = round((now - last_ts).total_seconds() / 60.0, 2)
                needs_checkup = minutes_since_last > threshold
                last_visit_at = last_ts.isoformat()
                last_doctor_id = latest_visit.get("doctor_id")
                status = "overdue" if needs_checkup else "ok"

            if needs_checkup:
                overdue_count += 1

            reports.append(
                {
                    "patient_id": profile.get("patient_id"),
                    "patient_name": f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip(),
                    "status": status,
                    "needs_checkup": needs_checkup,
                    "total_visits": len(visits),
                    "last_doctor_id": last_doctor_id,
                    "last_visit_at": last_visit_at,
                    "minutes_since_last_visit": minutes_since_last,
                }
            )

        return {
            "threshold_minutes": threshold,
            "checked_patients": len(reports),
            "patients_needing_checkup": overdue_count,
            "patients": reports,
            "evaluated_at": now.isoformat(),
        }

    def _get_latest_visit(
        self, visits: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        latest_visit = None
        latest_ts = None

        for visit in visits:
            ts = self._parse_timestamp(visit.get("timestamp"))
            if ts is None:
                continue
            if latest_ts is None or ts >= latest_ts:
                latest_ts = ts
                latest_visit = visit

        return latest_visit

    @staticmethod
    def _parse_timestamp(value: Any) -> Optional[datetime]:
        if isinstance(value, datetime):
            if value.tzinfo is not None:
                return value.astimezone(timezone.utc).replace(tzinfo=None)
            return value
        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is not None:
                    return parsed.astimezone(timezone.utc).replace(tzinfo=None)
                return parsed
            except ValueError:
                return None
        return None