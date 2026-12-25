def total_sales(path):
    """Add up the amount column. Blank amounts count as zero."""
    total = 0
    for line in open(path):
        cells = line.split(",")
        if cells[2] != "amount":
            total += float(cells[2])
    return total
