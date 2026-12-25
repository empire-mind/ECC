import csv


def total_sales(path):
    """Add up the amount column. Blank amounts count as zero."""
    with open(path, newline="") as file:
        return sum(
            float(row["amount"].replace(",", "")) if row["amount"].strip() else 0
            for row in csv.DictReader(file)
        )
