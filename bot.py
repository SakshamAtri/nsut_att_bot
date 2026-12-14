import math
import os
import re
import time
import ddddocr
from dotenv import load_dotenv
from fpdf import FPDF
from fpdf.fonts import FontFace
from playwright.sync_api import sync_playwright

load_dotenv()
USER_ID = os.getenv("NSUT_USER")
PASSWORD = os.getenv("NSUT_PASS")

ocr = ddddocr.DdddOcr(show_ad=False)


def solve_nsut_captcha(banner_frame) -> str:
    """Finds the CAPTCHA image right next to the CAPTCHA input box and reads the digits."""
    captcha_input = banner_frame.get_by_role("textbox", name="Type text here")
    captcha_row = banner_frame.locator("tr").filter(has=captcha_input).last
    captcha_img = captcha_row.locator("img").first

    image_bytes = captcha_img.screenshot()
    raw_text = ocr.classification(image_bytes)
    return "".join(ch for ch in raw_text if ch.isdigit())


def calculate_75_quota(attended: int, total: int) -> tuple[float, str]:
    """Returns (percentage, action_needed_text) for the 75% attendance requirement."""
    if total == 0:
        return 0.0, "No classes held yet"

    pct = (attended / total) * 100

    if pct < 75.0:
        # Solve: (attended + x) / (total + x) >= 0.75  =>  x >= 3*total - 4*attended
        needed = math.ceil(3 * total - 4 * attended)
        return pct, f"Attend next {needed} class{'es' if needed != 1 else ''}"
    else:
        # Solve: attended / (total + y) >= 0.75  =>  y <= (4*attended - 3*total) / 3
        can_bunk = math.floor((4 * attended - 3 * total) / 3)
        if can_bunk > 0:
            return pct, f"Safe (can miss {can_bunk})"
        return pct, "Safe (0 buffer)"


class AttendancePDF(FPDF):
    def header(self):
        self.set_fill_color(28, 40, 51)
        self.rect(0, 0, 297, 24, "F")
        self.set_text_color(255, 255, 255)
        self.set_font("Helvetica", "B", 15)
        self.set_y(6)
        self.cell(0, 8, f"NSUT Overall Subject Attendance & 75% Quota Report  |  {USER_ID}", align="C", new_x="LMARGIN", new_y="NEXT")
        self.set_font("Helvetica", "", 9)
        self.set_text_color(210, 215, 220)
        self.cell(0, 5, f"Generated on {time.strftime('%d %b %Y, %I:%M %p')}", align="C")
        self.ln(14)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 8, "Formula: Classes Needed = ceil(3 * Total - 4 * Attended)  |  Page " + str(self.page_no()), align="C")


def create_clean_pdf(records: list[dict], filename: str = "Subject_Attendance.pdf"):
    """Generates a clean, well-aligned landscape PDF table."""
    pdf = AttendancePDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    total_subjects = len(records)
    below_75 = sum(1 for r in records if r["pct"] < 75.0 and r["total"] > 0)
    overall_att = sum(r["attended"] for r in records)
    overall_tot = sum(r["total"] for r in records)
    overall_pct = (overall_att / overall_tot * 100) if overall_tot else 0.0

    # Summary KPI strip
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(30, 30, 30)
    pdf.set_fill_color(235, 241, 246)
    summary_text = (
        f"   Overall Attendance: {overall_pct:.2f}% ({overall_att}/{overall_tot} classes)    |    "
        f"Total Subjects: {total_subjects}    |    "
        f"Subjects Below 75%: {below_75}"
    )
    pdf.cell(0, 11, summary_text, fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)

    # Clean, proportional table using fpdf2's native table engine
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_draw_color(200, 206, 212)

    header_style = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=(44, 62, 80))
    red_style = FontFace(emphasis="BOLD", color=(192, 57, 43), fill_color=(253, 237, 236))
    red_row_style = FontFace(color=(30, 30, 30), fill_color=(253, 237, 236))
    green_style = FontFace(emphasis="BOLD", color=(30, 132, 73))
    muted_style = FontFace(color=(120, 120, 120))

    with pdf.table(
        col_widths=(30, 112, 24, 24, 32, 55),
        text_align=("LEFT", "LEFT", "CENTER", "CENTER", "CENTER", "CENTER"),
        line_height=7,
        padding=2.5,
        cell_fill_color=(247, 249, 250),
        cell_fill_mode="ROWS",
    ) as table:
        # Header Row
        hdr = table.row(style=header_style)
        for title in ["Code", "Subject Name", "Attended", "Total", "Attendance %", "75% Quota Action"]:
            hdr.cell(title)

        # Data Rows
        for rec in records:
            is_short = rec["pct"] < 75.0 and rec["total"] > 0
            row = table.row(style=red_row_style if is_short else None)

            row.cell(rec["code"])
            row.cell(rec["name"])
            row.cell(str(rec["attended"]))
            row.cell(str(rec["total"]))

            pct_str = f"{rec['pct']:.2f}%" if rec["total"] > 0 else "N/A"
            if is_short:
                row.cell(pct_str, style=red_style)
                row.cell(rec["action"], style=red_style)
            elif rec["total"] > 0:
                row.cell(pct_str, style=green_style)
                row.cell(rec["action"], style=green_style)
            else:
                row.cell(pct_str, style=muted_style)
                row.cell(rec["action"], style=muted_style)

    save_path = os.path.abspath(filename)
    pdf.output(save_path)
    print(f"\nSuccess! Clean attendance PDF saved to:\n{save_path}")


def extract_first_int(cell_text: str) -> int:
    """Safely extracts only the first integer from a cell (never merging '78.43' into 7843)."""
    match = re.search(r"\b(\d+)\b", cell_text)
    return int(match.group(1)) if match else 0


def parse_nsut_attendance_table(data_frame) -> list[dict]:
    """
    Grabs the LAST attendance summary table (Overall attendance at the bottom)
    and extracts Present and Total Classes cleanly without mixing in percentages.
    """
    tables = data_frame.locator("table").all()
    candidate_tables = []

    for tbl in tables:
        txt = tbl.inner_text()
        if ("Present" in txt or "Attended" in txt) and "CR-Class Rescheduled" not in txt:
            rows = tbl.locator("tr").all()
            parsed = [[c.inner_text().strip().replace("\n", " ") for c in r.locator("th, td").all()] for r in rows]
            parsed = [r for r in parsed if len(r) >= 3]
            if len(parsed) >= 3:
                candidate_tables.append(parsed)

    if not candidate_tables:
        raise RuntimeError("Could not locate any attendance summary table on the page.")

    target_rows = candidate_tables[-1]

    print("\n--- Raw Overall NSUT Table Rows ---")
    for r in target_rows:
        print(r)
    print("-----------------------------------\n")

    # Locate the row containing subject codes
    header_idx = 0
    for idx, r in enumerate(target_rows):
        if any(prefix in "".join(r) for prefix in ("FCFO", "ITEC", "ITIT", "ITMT", "VANH")):
            header_idx = idx
            break

    header_row = target_rows[header_idx]
    records = []

    total_row = None
    present_row = None
    absent_row = None

    for r in target_rows[header_idx + 1:]:
        label = r[0].lower()
        # Ignore percentage rows ('%', 'percentage')
        if "%" in label or "percent" in label:
            continue
        if ("overall" in label or "total" in label or "held" in label or "class" in label) and "present" not in label and "absent" not in label:
            total_row = r
        elif "present" in label or "attended" in label:
            present_row = r
        elif "absent" in label:
            absent_row = r

    # Pair subject codes with full names from the bottom legend
    subject_map = {}
    for line in data_frame.locator("body").inner_text().splitlines():
        if "-" in line and any(code in line for code in header_row[1:]):
            parts = line.split("-", 1)
            subject_map[parts[0].strip()] = parts[1].strip()

    for col_idx in range(1, len(header_row)):
        code = header_row[col_idx].strip()
        if not code or "Overall" in code or "Total" in code:
            continue

        att = extract_first_int(present_row[col_idx]) if present_row else 0
        if total_row:
            tot = extract_first_int(total_row[col_idx])
        elif absent_row:
            tot = att + extract_first_int(absent_row[col_idx])
        else:
            tot = 0

        pct, action = calculate_75_quota(att, tot)
        records.append({
            "code": code,
            "name": subject_map.get(code, code),
            "attended": att,
            "total": tot,
            "pct": pct,
            "action": action,
        })

    return records


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        page.on("dialog", lambda dialog: dialog.accept())

        print("Opening NSUT IMS Portal...")
        page.goto("https://www.imsnsit.org/imsnsit/")
        page.get_by_role("link", name="Student Login").click()

        banner = page.locator('frame[name="banner"]').content_frame

        attempts = 0
        logged_in = False

        while attempts < 5 and not logged_in:
            attempts += 1
            print(f"\nLogin attempt {attempts}...")

            banner.get_by_role("textbox", name="Enter userid").wait_for(state="visible")
            banner.get_by_role("textbox", name="Enter userid").fill(USER_ID)
            banner.get_by_role("textbox", name="Enter password").fill(PASSWORD)

            captcha_code = solve_nsut_captcha(banner)
            print(f"OCR read CAPTCHA as: '{captcha_code}'")

            if len(captcha_code) < 4:
                page.goto("https://www.imsnsit.org/imsnsit/")
                page.get_by_role("link", name="Student Login").click()
                banner = page.locator('frame[name="banner"]').content_frame
                continue

            banner.get_by_role("textbox", name="Type text here").fill(captcha_code)
            banner.get_by_role("button", name="Login").click()
            time.sleep(2)

            if banner.get_by_role("link", name="My Activities").is_visible():
                logged_in = True
                print("Logged in successfully!")
            else:
                print("CAPTCHA was wrong, retrying...")

        if not logged_in:
            print("\nCould not auto-solve after 5 tries. Solve it manually in the browser.")
            input("Press Enter here once you are logged in...")

        # Navigate to Attendance
        print("Opening My Activities -> My Attendance...")
        banner.get_by_role("link", name="My Activities").click()

        top_frame = page.locator('frame[name="top"]').content_frame
        top_frame.get_by_role("listitem").filter(has_text="ATTENDANCEMy").locator("div").click()
        top_frame.get_by_role("link", name="My Attendance").click()

        # Select Year and Semester
        data_frame = page.locator('frame[name="data"]').content_frame
        data_frame.locator("#year").select_option("2026-27")
        data_frame.locator("#sem").select_option("3")
        data_frame.get_by_role("button", name="Submit").click()

        time.sleep(2)

        print("Parsing overall subject attendance & calculating 75% quota...")
        records = parse_nsut_attendance_table(data_frame)
        create_clean_pdf(records)

        # Clean logout
        print("Logging out...")
        banner.get_by_role("link", name="Logout").click()
        time.sleep(1)

        context.close()
        browser.close()


if __name__ == "__main__":
    run()