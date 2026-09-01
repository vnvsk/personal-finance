"""Google Sheets synchronization module for personal finance data."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import openpyxl
import pandas as pd

CREDENTIALS_PATH = Path(__file__).resolve().parent.parent / "config" / "google_sheets_credentials.json"


class GoogleSheetsSync:
    @classmethod
    def is_configured(cls) -> bool:
        return CREDENTIALS_PATH.exists()

    @classmethod
    def sync_workbook_to_google_sheets(
        cls,
        excel_path: Path,
        spreadsheet_title: str = "Family Financial Master Tally"
    ) -> Dict[str, Any]:
        """Syncs all sheets from the master Excel workbook to Google Sheets."""
        if not cls.is_configured():
            return {
                "status": "config_required",
                "message": (
                    f"Google Sheets Service Account credentials not found at `{CREDENTIALS_PATH}`. "
                    "Place your Google Cloud Service Account JSON file at this path to enable live cloud sync. "
                    f"In the meantime, you can upload `{excel_path}` directly to Google Drive / Google Sheets!"
                ),
                "excel_path": str(excel_path)
            }

        try:
            import gspread
            from google.oauth2.service_account import Credentials

            scopes = [
                "https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive"
            ]
            creds = Credentials.from_service_account_file(str(CREDENTIALS_PATH), scopes=scopes)
            client = gspread.authorize(creds)

            try:
                sheet = client.open(spreadsheet_title)
            except gspread.SpreadsheetNotFound:
                sheet = client.create(spreadsheet_title)

            wb = openpyxl.load_workbook(excel_path, data_only=True)
            synced_sheets = []

            for sname in wb.sheetnames:
                ws = wb[sname]
                data = []
                for row in ws.iter_rows(values_only=True):
                    if any(v is not None for v in row):
                        data.append([str(v) if v is not None else "" for v in row])

                if data:
                    try:
                        gws = sheet.worksheet(sname)
                    except gspread.WorksheetNotFound:
                        gws = sheet.add_worksheet(title=sname, rows=max(100, len(data)), cols=max(20, len(data[0])))

                    gws.clear()
                    gws.update(data)
                    synced_sheets.append(sname)

            return {
                "status": "success",
                "spreadsheet_title": spreadsheet_title,
                "spreadsheet_url": sheet.url,
                "synced_sheets_count": len(synced_sheets),
                "synced_sheets": synced_sheets
            }
        except Exception as e:
            return {
                "status": "error",
                "message": f"Google Sheets Sync failed: {str(e)}",
                "excel_path": str(excel_path)
            }
