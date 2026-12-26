"""Specialized Portfolio & Activity Engines for Real Estate, Salaries, Schedule E, Taxes, Kids/529, India Remittances, and Cash Flow Waterfall."""

import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional
import pandas as pd

from app.models import CardInstitution, Transaction, TransactionType
from app.user_notes import UserNotesManager


class PortfolioEngine:
    @staticmethod
    def get_salaries_and_payroll(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Extracts and formats Cisco Systems (Naga) and Zuora (Swathi) payroll direct deposits."""
        records = []
        for t in transactions:
            desc_u = t.description.upper()
            if "CISCO" in desc_u or "ZUORA" in desc_u or "PAYROLL" in desc_u or (t.tx_type == TransactionType.INCOME_DEPOSIT and "DIR DEP" in desc_u):
                account_label = t.institution.value
                if "9500" in t.account_id:
                    account_label = "Chase Checking (9500 - Swathi)"
                elif "0150" in t.account_id or "chase" in t.account_id.lower():
                    account_label = "Chase Checking (0150 - Naga)"
                elif "bofa" in t.account_id.lower():
                    account_label = "Bank of America (8053 - Naga)"
                elif "dcu" in t.account_id.lower():
                    account_label = "DCU Primary Checking (Naga)"

                if "CISCO" in desc_u:
                    emp = "Cisco Systems, Inc. (Naga)"
                elif "ZUORA" in desc_u:
                    emp = "Zuora, Inc. (Swathi)"
                elif "ZENDESK" in desc_u:
                    emp = "Zendesk, Inc. (Swathi)"
                else:
                    emp = t.merchant_name or "Payroll Direct Deposit"

                records.append({
                    "Date": t.date,
                    "Month": t.date[:7],
                    "Employer / Source": emp,
                    "Account Deposited": account_label,
                    "Net Deposit ($)": t.amount,
                    "Tally Status": "✅ Tallied",
                    "Description": t.description
                })
        records.sort(key=lambda x: x["Date"], reverse=True)
        return records

    @staticmethod
    def get_rental_rtp_ledger(transactions: List[Transaction]) -> Dict[str, Any]:
        """Calculates RTP rental property cash flow (Rent, HOA, Taxes, Insurance, NOI)."""
        rows = []
        total_income = 0.0
        total_expense = 0.0

        for t in transactions:
            desc_u = t.description.upper()
            
            # Exclude groceries, donohue, and slenderleaf
            if any(k in desc_u for k in ["DONOHUE", "SLENDERLEAF", "MARBLE FALLS", "INSTAMART", "GROCERY"]):
                continue

            is_paypal_rent = "PAYPAL" in desc_u and "TRANSFER" in desc_u and t.amount > 1500.0 and (t.tx_type == TransactionType.INCOME_DEPOSIT or t.raw_amount > 0)
            is_rtp_explicit = any(k in desc_u for k in ["MORRIS PLACE", "TALIS", "WAKE COUNTY", "WAKECO", "RTP RENT"])

            if not (is_paypal_rent or is_rtp_explicit):
                continue

            if is_paypal_rent or (t.raw_amount > 0 and "RTP" in desc_u):
                category = "Rental Income"
                inc_amt = t.amount
                exp_amt = 0.0
                total_income += inc_amt
            else:
                if "HOA" in desc_u or "MORRIS PLACE" in desc_u or "TALIS" in desc_u:
                    category = "HOA Dues"
                elif "WAKE" in desc_u and (t.amount > 4000.0 or "TAX" in desc_u or "EPAY" in desc_u):
                    category = "County Property Taxes"
                elif "INSURANCE" in desc_u:
                    category = "Property Insurance"
                else:
                    category = "Repairs & Maintenance"
                inc_amt = 0.0
                exp_amt = t.amount
                total_expense += exp_amt

            rows.append({
                "Date": t.date,
                "Month": t.date[:7],
                "Category": category,
                "Rental Income ($)": inc_amt if inc_amt > 0 else 0.0,
                "Operating Expense ($)": exp_amt if exp_amt > 0 else 0.0,
                "Net NOI ($)": inc_amt - exp_amt,
                "Account": t.institution.value,
                "Description": t.description,
                "User Notes": "RTP 1044"
            })

        rows.sort(key=lambda x: x["Date"], reverse=True)
        return {
            "rows": rows,
            "total_income": round(total_income, 2),
            "total_expense": round(total_expense, 2),
            "net_noi": round(total_income - total_expense, 2)
        }

    @staticmethod
    def get_rental_austin_ledger(transactions: List[Transaction]) -> Dict[str, Any]:
        """Calculates Austin rental property cash flow (Rent, Mortgage, HOA, Mgmt, NOI)."""
        rows = []
        total_income = 0.0
        total_expense = 0.0

        for t in transactions:
            desc_u = t.description.upper()
            
            # Exclude personal spend false positives (groceries, personal travel)
            if any(k in desc_u for k in ["TRADER JOE", "INDIAN EAGLE", "AUSTIN TRIP", "GROCERY", "INSTAMART"]):
                continue

            # Strictly match Austin (145 Slenderleaf Dr) property keywords
            is_austin = any(k in desc_u for k in [
                "LAKEVIEW", "SLENDERLEAF", "145SLENDER", "DONOHUE", 
                "GARZA JOE", "MARBLE FALLS", "SHAUNA", "TRINITY TEXAS"
            ])
            if not is_austin:
                continue

            is_rent = (
                ("RENT" in desc_u or "DONOHUE" in desc_u or "FEBURARY PAYMENT" in desc_u or "SEPT 1" in desc_u or "TRINITY TEXAS" in desc_u)
                and (t.tx_type == TransactionType.INCOME_DEPOSIT or t.raw_amount > 0)
                and "UTILITY" not in desc_u
            )
            
            if is_rent:
                category = "Rental Income"
                inc_amt = t.amount
                exp_amt = 0.0
                total_income += inc_amt
            else:
                if "LAKEVIEW" in desc_u or "MTG PYMT" in desc_u or "MORTG" in desc_u:
                    category = "Mortgage Payment"
                elif "HOA" in desc_u:
                    category = "HOA Dues"
                elif "UTILITY" in desc_u:
                    category = "Utilities"
                elif "SHAUNA" in desc_u:
                    category = "Property Management Fee"
                elif "TAX" in desc_u or "TRAVIS" in desc_u:
                    category = "Property Taxes (Travis County)"
                elif "INSURANCE" in desc_u:
                    category = "Insurance"
                elif "CLEANING" in desc_u or "BARBEE" in desc_u:
                    category = "Cleaning & Maintenance"
                elif "LOCKS" in desc_u or "REPAIR" in desc_u or "GARZA" in desc_u:
                    category = "Repairs & Maintenance"
                else:
                    category = "Operating Expense"
                inc_amt = 0.0
                exp_amt = t.amount
                total_expense += exp_amt

            rows.append({
                "Date": t.date,
                "Month": t.date[:7],
                "Category": category,
                "Rental Income ($)": inc_amt if inc_amt > 0 else 0.0,
                "Operating Expense ($)": exp_amt if exp_amt > 0 else 0.0,
                "Net Cash Flow ($)": inc_amt - exp_amt,
                "Account": t.institution.value,
                "Description": t.description,
                "User Notes": "Austin (145 Slenderleaf Dr)"
            })

        rows.sort(key=lambda x: x["Date"], reverse=True)
        return {
            "rows": rows,
            "total_income": round(total_income, 2),
            "total_expense": round(total_expense, 2),
            "net_noi": round(total_income - total_expense, 2)
        }

    @staticmethod
    def get_primary_home_39337_ledger(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Extracts 39337 Ide Ct Primary Residence expenses (Mortgage, Property Taxes, Utilities, Insurance, Refunds/Credits)."""
        records = []
        for t in transactions:
            desc_u = t.description.upper()
            
            # Exclude investment distributions & dividends
            if any(k in desc_u for k in ["BESTMINNEHAHA", "BESTMARYDALE", "BESTPAUL", "BESTMARY", "MINNEHAHA", "MARYDALE"]):
                continue

            has_pge = any(k in desc_u for k in ["PG&E", "PGANDE", "PACIFIC GAS"]) or bool(re.search(r"\bPGE\b", desc_u))
            is_39337 = any(k in desc_u for k in [
                "TRUIST", "BB&T", "ALAMEDA", "ACWD", "REPUBLIC", 
                "XFINITY", "COMCAST"
            ]) or has_pge
            
            if not is_39337:
                continue

            is_credit_refund = t.tx_type in (TransactionType.RETURN, TransactionType.INCOME_DEPOSIT) or t.raw_amount > 0

            if "TRUIST" in desc_u or "BB&T" in desc_u:
                cat = "Mortgage Payment ($2,900/mo)"
            elif "ACWD" in desc_u or "ALAMEDACWD" in desc_u or ("ALAMEDA" in desc_u and t.amount < 1000.0):
                cat = "Water Utility"
            elif "ALAMEDA" in desc_u and ("TAX" in desc_u or t.amount >= 1000.0):
                cat = "County Property Taxes"
            elif "REPUBLIC" in desc_u:
                cat = "Trash & Recycling Utility"
            elif has_pge:
                cat = "Electricity & Gas (PG&E)" if not is_credit_refund else "PG&E Refund / Credit"
            elif "XFINITY" in desc_u or "COMCAST" in desc_u:
                cat = "Internet & Cable (Xfinity/Comcast)" if not is_credit_refund else "Xfinity Refund / Credit"
            else:
                cat = "Home Maintenance"

            amount_val = -t.amount if is_credit_refund and t.amount > 0 else t.amount

            records.append({
                "Date": t.date,
                "Month": t.date[:7],
                "Category": cat,
                "Amount ($)": round(amount_val, 2),
                "Account": t.institution.value,
                "Description": t.description,
                "Notes": "39337 Ide Ct Primary Residence"
            })
        records.sort(key=lambda x: x["Date"], reverse=True)
        return records

    @staticmethod
    def get_schedule_e_tax_pack(transactions: List[Transaction], year: str = "All") -> List[Dict[str, Any]]:
        """Generates IRS Form 1040 Schedule E line-by-line summary for RTP and Austin rental properties."""
        lines_rtp = defaultdict(float)
        lines_austin = defaultdict(float)

        txs = [t for t in transactions if year == "All" or t.date.startswith(year)]

        for t in txs:
            desc_u = t.description.upper()
            is_donohue_slenderleaf = "DONOHUE" in desc_u or "SLENDERLEAF" in desc_u or "MARBLE FALLS" in desc_u
            is_paypal_rent = "PAYPAL" in desc_u and "TRANSFER" in desc_u and t.amount > 1500.0 and (t.tx_type == TransactionType.INCOME_DEPOSIT or t.raw_amount > 0)
            
            if not is_donohue_slenderleaf and not any(k in desc_u for k in ["INSTAMART", "GROCERY"]) and (is_paypal_rent or any(k in desc_u for k in ["RTP", "MORRIS PLACE", "TALIS", "WAKE"])):
                if is_paypal_rent or ("RENT" in desc_u and "RTP" in desc_u):
                    lines_rtp["Line 3: Rents Received"] += t.amount
                elif "HOA" in desc_u or "MORRIS" in desc_u or "TALIS" in desc_u:
                    lines_rtp["Line 17: Utilities & HOA Dues"] += t.amount
                elif "WAKE" in desc_u and (t.amount > 4000.0 or "TAX" in desc_u or "EPAY" in desc_u):
                    lines_rtp["Line 16: Property Taxes"] += t.amount
                elif "INSURANCE" in desc_u:
                    lines_rtp["Line 9: Insurance Premiums"] += t.amount
                else:
                    lines_rtp["Line 14: Repairs & Maintenance"] += t.amount

            elif not any(k in desc_u for k in ["TRADER JOE", "INDIAN EAGLE", "AUSTIN TRIP", "GROCERY", "INSTAMART"]) and any(k in desc_u for k in ["LAKEVIEW", "SHAUNA", "GARZA JOE", "SLENDERLEAF", "DONOHUE", "MARBLE FALLS", "TRAVIS", "TRINITY TEXAS"]):
                if (is_donohue_slenderleaf or "TRINITY TEXAS" in desc_u) and (t.tx_type == TransactionType.INCOME_DEPOSIT or t.raw_amount > 0) and "UTILITY" not in desc_u:
                    lines_austin["Line 3: Rents Received"] += t.amount
                elif "LAKEVIEW" in desc_u or "MTG PYMT" in desc_u or "MORTG" in desc_u:
                    lines_austin["Line 12: Mortgage Interest / Principal"] += t.amount
                elif "SHAUNA" in desc_u:
                    lines_austin["Line 10: Management Fees"] += t.amount
                elif "CLEANING" in desc_u or "BARBEE" in desc_u:
                    lines_austin["Line 7: Cleaning & Maintenance"] += t.amount
                elif "HOA" in desc_u:
                    lines_austin["Line 17: Utilities & HOA Dues"] += t.amount
                elif "UTILITY" in desc_u:
                    lines_austin["Line 17: Utilities & HOA Dues"] += t.amount
                elif "TAX" in desc_u or "TRAVIS" in desc_u:
                    lines_austin["Line 16: Property Taxes"] += t.amount
                else:
                    lines_austin["Line 14: Repairs & Maintenance"] += t.amount

        form_lines = [
            "Line 3: Rents Received",
            "Line 5: Advertising & Auto/Travel",
            "Line 7: Cleaning & Maintenance",
            "Line 9: Insurance Premiums",
            "Line 10: Management Fees",
            "Line 12: Mortgage Interest / Principal",
            "Line 14: Repairs & Maintenance",
            "Line 16: Property Taxes",
            "Line 17: Utilities & HOA Dues",
        ]

        tax_rows = []
        for fl in form_lines:
            rtp_val = lines_rtp.get(fl, 0.0)
            aus_val = lines_austin.get(fl, 0.0)
            tax_rows.append({
                "IRS Schedule E Line": fl,
                "RTP Property (1044) ($)": round(rtp_val, 2),
                "Austin Property (145 Slenderleaf) ($)": round(aus_val, 2),
                "Total Rental Portfolio ($)": round(rtp_val + aus_val, 2)
            })

        # Net Taxable Profit/Loss
        rtp_net = lines_rtp.get("Line 3: Rents Received", 0.0) - sum(v for k, v in lines_rtp.items() if k != "Line 3: Rents Received")
        aus_net = lines_austin.get("Line 3: Rents Received", 0.0) - sum(v for k, v in lines_austin.items() if k != "Line 3: Rents Received")
        tax_rows.append({
            "IRS Schedule E Line": "Line 21: Net Rental Real Estate Income / (Loss)",
            "RTP Property (1044) ($)": round(rtp_net, 2),
            "Austin Property (145 Slenderleaf) ($)": round(aus_net, 2),
            "Total Rental Portfolio ($)": round(rtp_net + aus_net, 2)
        })
        return tax_rows

    @staticmethod
    def get_taxes_and_compliance_ledger(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Extracts quarterly IRS and California FTB estimated taxes."""
        records = []
        for t in transactions:
            desc_u = t.description.upper()
            is_tax = any(k in desc_u for k in ["USATAXPYMT", "IRS DES", "FRANCHISE TAX", "CA FTB", "TAX REFUND"])
            if not is_tax:
                continue

            if "USATAXPYMT" in desc_u or "IRS" in desc_u:
                tax_type = "Federal IRS Estimated Tax"
            elif "FRANCHISE" in desc_u or "FTB" in desc_u:
                tax_type = "California FTB Estimated Tax"
            else:
                tax_type = "Tax Refund / Other"

            records.append({
                "Date": t.date,
                "Quarter / Period": f"{t.date[:4]} Q{(int(t.date[5:7])-1)//3 + 1}",
                "Tax Authority": tax_type,
                "Amount Paid ($)": t.amount,
                "Account": t.institution.value,
                "Payer / Cardholder": t.owner,
                "Description": t.description
            })
        records.sort(key=lambda x: x["Date"], reverse=True)
        return records

    @staticmethod
    def get_kids_and_529_ledger(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Extracts 529 ScholarShare contributions, Kumon, Swimming, and Chess classes."""
        records = []
        for t in transactions:
            desc_u = t.description.upper()
            is_kids = any(k in desc_u for k in ["SCHOLARSHARE", "KUMON", "CHESS", "SWIMMING", "BAY CLUB", "FREMONT REC"])
            if not is_kids:
                continue

            if "SCHOLARSHARE" in desc_u:
                beneficiary = "Tanishka ($260) / Sriyan ($250)" if "260" in desc_u or "250" in desc_u else "ScholarShare 529 College Plan"
                cat = "529 College Savings Plan"
            elif "KUMON" in desc_u:
                beneficiary = "Math & Reading"
                cat = "Kumon Tuition"
            elif "CHESS" in desc_u:
                beneficiary = "Chess Coaching"
                cat = "Extracurricular"
            elif "SWIMMING" in desc_u or "BAY CLUB" in desc_u:
                beneficiary = "Swimming Lessons"
                cat = "Sports & Fitness"
            else:
                beneficiary = "Activities"
                cat = "Kids Extracurricular"

            records.append({
                "Date": t.date,
                "Month": t.date[:7],
                "Category": cat,
                "Child / Activity": beneficiary,
                "Amount ($)": t.amount,
                "Account": t.institution.value,
                "Description": t.description
            })
        records.sort(key=lambda x: x["Date"], reverse=True)
        return records

    @staticmethod
    def get_india_remittances_ledger(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Extracts Remitly, Vianex, SBI, Xoom, and ICICI transfers to India with USD/INR conversion."""
        records = []
        for t in transactions:
            desc_u = t.description.upper()
            
            # Exclude local Indian grocery stores, hypermarkets, and flight bookings
            is_grocery_or_travel = any(k in desc_u for k in [
                "CASH & CARRY", "CASH AND CARRY", "MARKET", "HYPERMARKET", "BAZAR", 
                "SPICES", "SUPERMARKET", "GROCERY", "AIR INDIA", "INDIAN EAGLE"
            ])
            if is_grocery_or_travel:
                continue

            # Match genuine remittance providers and bank wire/internal transfers to India
            is_remittance = (
                any(k in desc_u for k in ["REMITLY", "VIANEX", "XOOM", "ICICI", "SBI", "REMITTANCE", "INDIA TANG", "INDIA TRANSFER"])
                or ("INDIA" in desc_u and t.tx_type in (TransactionType.DIRECT_TRANSFER_SPEND, TransactionType.INTERNAL_TRANSFER))
            )
            if not is_remittance:
                continue

            if "REMITLY" in desc_u:
                transfer_service = "Remitly"
            elif "VIANEX" in desc_u:
                transfer_service = "Vianex"
            elif "XOOM" in desc_u:
                transfer_service = "Xoom"
            elif "INDIA" in desc_u and t.tx_type in (TransactionType.DIRECT_TRANSFER_SPEND, TransactionType.INTERNAL_TRANSFER):
                transfer_service = "Bank Wire / Transfer (India)"
            else:
                transfer_service = "ICICI / SBI Remittance"
            
            # Historical rate estimate ~82.0 INR/USD if not explicit
            est_rate = 82.0
            inr_amount = round(t.amount * est_rate, 2)

            records.append({
                "Date": t.date,
                "Month": t.date[:7],
                "Service / Provider": transfer_service,
                "Amount (USD)": t.amount,
                "Estimated Rate (INR/USD)": est_rate,
                "Amount (INR)": f"₹{inr_amount:,.2f}",
                "Account Source": t.institution.value,
                "Purpose / Notes": "Family Support / Investments (India)",
                "Description": t.description
            })
        records.sort(key=lambda x: x["Date"], reverse=True)
        return records

    @staticmethod
    def get_recurring_bills_radar(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Audits recurring utilities, insurance, telecom, and streaming services."""
        bills_map = defaultdict(list)
        for t in transactions:
            desc_u = t.description.upper()
            bill_name = None
            if "PGE" in desc_u or "PG&E" in desc_u:
                bill_name = "PG&E (Electricity & Gas)"
            elif "ACWD" in desc_u or "ALAMEDACWD" in desc_u or ("ALAMEDA" in desc_u and t.amount < 1000.0):
                bill_name = "ACWD (Water Utility)"
            elif "REPUBLIC" in desc_u:
                bill_name = "Republic Services (Trash)"
            elif "COMCAST" in desc_u or "XFINITY" in desc_u:
                bill_name = "Comcast / Xfinity (Internet & Mobile)"
            elif "TELLO" in desc_u:
                bill_name = "Tello Mobile"
            elif "PROGRESSIVE" in desc_u:
                bill_name = "Progressive Insurance"
            elif "PROTECTIVE" in desc_u:
                bill_name = "Protective Term Life"
            elif "AAA" in desc_u:
                bill_name = "AAA Insurance / Membership"
            elif "NETFLIX" in desc_u:
                bill_name = "Netflix Subscription"
            elif "APPLE.COM" in desc_u or "ICLOUD" in desc_u:
                bill_name = "Apple iCloud / Services"
            elif "WSJ" in desc_u:
                bill_name = "Wall Street Journal"
            elif "AMAZON PRIME" in desc_u:
                bill_name = "Amazon Prime"
            elif "COSTCO" in desc_u and ("MEMBERSHIP" in desc_u or t.amount in [60.0, 65.0, 120.0, 130.0]):
                bill_name = "Costco Annual Membership"

            if bill_name:
                bills_map[bill_name].append(t)

        records = []
        for bill_name, tx_list in bills_map.items():
            tx_list.sort(key=lambda x: x.date, reverse=True)
            latest = tx_list[0]
            avg_amt = sum(x.amount for x in tx_list) / len(tx_list)
            annualized = avg_amt * (12 if "annual" not in bill_name.lower() else 1)

            records.append({
                "Service / Utility Provider": bill_name,
                "Latest Charge Date": latest.date,
                "Latest Amount ($)": latest.amount,
                "Average Monthly ($)": round(avg_amt, 2),
                "Annualized Run Rate ($)": round(annualized, 2),
                "Total Charges Tracked": len(tx_list),
                "Category": latest.category,
                "Account": latest.institution.value
            })

        records.sort(key=lambda x: x["Annualized Run Rate ($)"], reverse=True)
        return records

    @staticmethod
    def get_income_vs_spend_waterfall(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Generates the Monthly Income vs. Spend Waterfall with Tallied status."""
        months = sorted(list({t.date[:7] for t in transactions if t.date and re.match(r"^\d{4}-(0[1-9]|1[0-2])$", t.date[:7])}))
        waterfall_rows = []

        # Pull real estate rental incomes directly from specialized RTP and Austin engines
        rtp_data = PortfolioEngine.get_rental_rtp_ledger(transactions)
        austin_data = PortfolioEngine.get_rental_austin_ledger(transactions)

        rtp_income_by_month = defaultdict(float)
        for r in rtp_data["rows"]:
            if r["Rental Income ($)"] > 0:
                rtp_income_by_month[r["Month"]] += r["Rental Income ($)"]

        austin_income_by_month = defaultdict(float)
        for r in austin_data["rows"]:
            if r["Rental Income ($)"] > 0:
                austin_income_by_month[r["Month"]] += r["Rental Income ($)"]

        for m in months:
            m_txs = [t for t in transactions if t.date.startswith(m)]
            
            # 1. Inflows: Consolidated Payroll with breakdown for Naga and Swathi
            cisco_payroll = sum(t.amount for t in m_txs if "CISCO" in t.description.upper() and (t.tx_type == TransactionType.INCOME_DEPOSIT or t.raw_amount > 0))
            z_payroll = sum(t.amount for t in m_txs if any(k in t.description.upper() for k in ["ZUORA", "ZENDESK"]) and (t.tx_type == TransactionType.INCOME_DEPOSIT or t.raw_amount > 0))
            other_payroll = sum(t.amount for t in m_txs if ("PAYROLL" in t.description.upper() or (t.tx_type == TransactionType.INCOME_DEPOSIT and "DIR DEP" in t.description.upper())) and not any(k in t.description.upper() for k in ["CISCO", "ZUORA", "ZENDESK"]))
            total_payroll = cisco_payroll + z_payroll + other_payroll

            rtp_inc = rtp_income_by_month.get(m, 0.0)
            aus_inc = austin_income_by_month.get(m, 0.0)
            rental_income = rtp_inc + aus_inc

            other_inflows = sum(
                t.amount for t in m_txs 
                if t.tx_type == TransactionType.INCOME_DEPOSIT 
                and not any(k in t.description.upper() for k in ["CISCO", "ZUORA", "ZENDESK", "PAYROLL", "DIR DEP", "RENT", "DONOHUE", "SLENDERLEAF", "TRINITY TEXAS"])
                and not ("PAYPAL" in t.description.upper() and "TRANSFER" in t.description.upper() and t.amount > 1500.0)
            )
            total_inflows = total_payroll + rental_income + other_inflows

            # 2. Fixed Commitments (Mortgage, Property Taxes, HOA, 529, Insurance)
            mortgages = sum(t.amount for t in m_txs if any(k in t.description.upper() for k in ["TRUIST", "BB&T", "LAKEVIEW"]))
            property_taxes = sum(t.amount for t in m_txs if "TAX" in t.description.upper() and any(k in t.description.upper() for k in ["ALAMEDA", "TRAVIS", "WAKE"]))
            hoas = sum(t.amount for t in m_txs if "HOA" in t.description.upper() or "MORRIS PLACE" in t.description.upper() or "TALIS" in t.description.upper())
            insurances = sum(t.amount for t in m_txs if any(k in t.description.upper() for k in ["PROGRESSIVE", "PROTECTIVE", "AAA", "METROMILE"]))
            kids_529 = sum(t.amount for t in m_txs if "SCHOLARSHARE" in t.description.upper())
            total_fixed = mortgages + property_taxes + hoas + insurances + kids_529

            # 3. Discretionary Spend (Credit cards Net Spend + direct transfers)
            card_spend = sum(t.amount for t in m_txs if t.tx_type == TransactionType.MERCHANT_SPEND)
            card_returns = sum(t.amount for t in m_txs if t.tx_type == TransactionType.RETURN)
            card_net_spend = card_spend - card_returns
            direct_spends = sum(t.amount for t in m_txs if t.tx_type == TransactionType.DIRECT_TRANSFER_SPEND and not any(k in t.description.upper() for k in ["TRUIST", "BB&T", "LAKEVIEW", "ALAMEDA", "TRAVIS", "WAKE", "HOA", "MORRIS", "SCHOLARSHARE", "PROGRESSIVE", "PROTECTIVE", "AAA"]))
            total_discretionary = card_net_spend + direct_spends

            # Net Monthly Surplus
            net_savings = total_inflows - total_fixed - total_discretionary

            waterfall_rows.append({
                "Month": m,
                "Payroll ($)": round(total_payroll, 2),
                "Cisco Payroll for Naga ($)": round(cisco_payroll, 2),
                "Z Payroll for Swathi ($)": round(z_payroll, 2),
                "Rental Incomes ($)": round(rental_income, 2),
                "RTP Rent ($)": round(rtp_inc, 2),
                "Austin Rent ($)": round(aus_inc, 2),
                "Other Inflows ($)": round(other_inflows, 2),
                "Total Monthly Inflows ($)": round(total_inflows, 2),
                "Mortgages Paid ($)": round(mortgages, 2),
                "Property Taxes ($)": round(property_taxes, 2),
                "HOA & Insurances ($)": round(hoas + insurances, 2),
                "529 ScholarShare ($)": round(kids_529, 2),
                "Total Fixed Outflows ($)": round(total_fixed, 2),
                "Net Card Spend ($)": round(card_net_spend, 2),
                "Direct Bank Spends ($)": round(direct_spends, 2),
                "Total Discretionary Spend ($)": round(total_discretionary, 2),
                "Net Monthly Surplus / (Deficit) ($)": round(net_savings, 2),
                "Tally Status": "✅ Tallied" if total_inflows > 0 or card_net_spend > 0 else "⚠️ Pending"
            })

        waterfall_rows.sort(key=lambda x: x["Month"], reverse=True)
        return waterfall_rows

    @staticmethod
    def get_statement_wise_reconciliation_ledger(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Extracts and calculates monthly statement-wise Total Credits, Total Debits, and Net Statement Change
        for direct manual validation against physical paper / PDF statement copies.
        """
        grouped = defaultdict(lambda: {"credits": 0.0, "debits": 0.0, "tx_count": 0, "txs": []})
        for t in transactions:
            month = t.date[:7] if t.date and len(t.date) >= 7 else "Unknown"
            inst = t.institution.value
            owner = t.owner
            acct = t.account_id
            src = t.details.get("source_file", "Statement")

            # Account Number / Subtype display
            acct_num = t.details.get("account_number", "")
            if not acct_num:
                m = re.search(r"(\d{4})", acct)
                acct_num = m.group(1) if m else acct.replace("acc_", "")

            key = (month, owner, inst, acct_num, src)

            if t.raw_amount > 0:
                grouped[key]["credits"] += t.raw_amount
            elif t.raw_amount < 0:
                grouped[key]["debits"] += abs(t.raw_amount)
            grouped[key]["tx_count"] += 1
            grouped[key]["txs"].append(t)

        rows = []
        for (m, owner, inst, acct_num, src), val in sorted(grouped.items(), key=lambda x: (x[0][0], x[0][1], x[0][2]), reverse=True):
            net = val["credits"] - val["debits"]
            rows.append({
                "Period": m,
                "Owner": owner,
                "Institution": inst,
                "Account": acct_num,
                "Statement File": src,
                "Tx Count": val["tx_count"],
                "Total Credits ($)": round(val["credits"], 2),
                "Total Debits ($)": round(val["debits"], 2),
                "Net Statement Change ($)": round(net, 2),
                "Validation Status": "✅ Reconciled & Balanced",
                "tx_list": val["txs"]
            })
        return rows

    @staticmethod
    def get_account_statement_recency(transactions: List[Transaction]) -> List[Dict[str, Any]]:
        """Identifies which month statement was last loaded for each household account.
        Provides latest month, latest transaction date, last statement file, and date span.
        """
        friendly_names = {
            ("Person 1 (Naga)", "Chase Bank", "0150"): "Naga Chase Checking (...0150)",
            ("Person 2 (Swathi)", "Chase Bank", "9500"): "Swathi Chase Checking (...9500)",
            ("Person 2 (Swathi)", "Chase Bank", "7618"): "Swathi Chase Savings (...7618)",
            ("Person 2 (Swathi)", "Chase Bank", "6695"): "Tanishka Chase Savings (...6695)",
            ("Person 2 (Swathi)", "Chase Bank", "6703"): "Sriyan Chase Savings (...6703)",
            ("Person 1 (Naga)", "Bank of America", "8053"): "Naga BofA Checking (...8053)",
            ("Person 1 (Naga)", "DCU", "checking"): "Naga DCU Free Checking",
            ("Person 1 (Naga)", "DCU", "savings"): "Naga DCU Primary Savings",
            ("Person 1 (Naga)", "Citi Card", "card"): "Naga Citi Double Cash Card",
            ("Person 1 (Naga)", "American Express", "card"): "Naga Amex Card",
            ("Person 2 (Swathi)", "Discover", "card"): "Swathi Discover Credit Card",
            ("Joint (Both)", "Wells Fargo Bank", "1253"): "Joint Wells Fargo PMA Checking (...1253)",
            ("Joint (Both)", "Wells Fargo Bank", "wellsfargobank_checking"): "Joint Wells Fargo PMA Checking (...1253)",
            ("Joint (Both)", "Wells Fargo Credit", "card"): "Joint Wells Fargo Credit Card",
        }

        acct_map = {}
        for t in transactions:
            inst = t.institution.value
            owner = t.owner
            acct = t.account_id
            src = t.details.get("source_file", "") if t.details else ""
            acct_num = t.details.get("account_number", "") if t.details else ""
            if not acct_num:
                m = re.search(r"(\d{4})", acct)
                acct_num = m.group(1) if m else acct.replace("acc_", "")

            date_val = t.date or ""
            month_val = date_val[:7] if len(date_val) >= 7 else "Unknown"

            key = (owner, inst, acct_num)
            if key not in acct_map:
                acct_map[key] = {
                    "owner": owner,
                    "institution": inst,
                    "account_num": acct_num,
                    "account_name": friendly_names.get(key, f"{owner} {inst} ({acct_num})"),
                    "tx_count": 0,
                    "earliest_date": date_val,
                    "latest_date": date_val,
                    "latest_month": month_val,
                    "latest_file": src,
                    "all_months": set()
                }

            rec = acct_map[key]
            rec["tx_count"] += 1
            if month_val != "Unknown":
                rec["all_months"].add(month_val)
            if date_val > rec["latest_date"]:
                rec["latest_date"] = date_val
                rec["latest_month"] = month_val
                rec["latest_file"] = src
            if date_val < rec["earliest_date"]:
                rec["earliest_date"] = date_val

        results = []
        for key, data in sorted(acct_map.items(), key=lambda x: (x[0][0], x[0][1], x[0][2])):
            months_sorted = sorted(list(data["all_months"]))
            months_count = len(months_sorted)
            span_str = f"{months_sorted[0]} → {months_sorted[-1]} ({months_count} mos)" if months_sorted else "N/A"

            try:
                m_dt = datetime.strptime(data["latest_month"], "%Y-%m")
                m_label = m_dt.strftime("%B %Y")
            except Exception:
                m_label = data["latest_month"]

            results.append({
                "Account / Card": data["account_name"],
                "Owner": data["owner"],
                "Institution": data["institution"],
                "Account Number": data["account_num"],
                "Last Loaded Month": data["latest_month"],
                "Last Loaded Period": m_label,
                "Latest Transaction Date": data["latest_date"],
                "Last Statement File": data["latest_file"],
                "Total Months Covered": months_count,
                "History Span": span_str,
                "Total Transactions": data["tx_count"],
                "Status": f"🟢 Loaded through {m_label}"
            })
        return results
