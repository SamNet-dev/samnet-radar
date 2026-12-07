# Contributing to SamNet Radar

Thanks for helping improve **SamNet Radar**!

## Ground Rules

1. **No Private Data or Secrets:** Never commit personal IPs (`10.*`, `192.168.*`, home WAN IPs), `.env` files, API tokens, AdSense IDs, or binary `.sqlite3` archives. Always run:
   ```bash
   python scripts/verify_sanitized.py
   ```
2. **Test Your Changes:**
   - Verify HTML/JS inline scripts (`web/**/*.html`) have zero syntax errors.
   - Verify `python scripts/sync_open_data.py` and `python examples/analyze_csv_pandas.py` pass if modifying data schemas.
3. **Respect Licensing & Attribution:**
   - Source code contributions are accepted under the **Apache License 2.0** ([LICENSE](LICENSE)) with visible attribution per [NOTICE](NOTICE).
   - Data utilities and exports follow **CC BY 4.0** ([data/LICENSE-DATA.md](data/LICENSE-DATA.md)).
