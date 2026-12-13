/**
 * Dán đoạn mã này vào Extensions -> Apps Script trong Google Sheet của bạn
 * Sau đó chọn Deploy -> Manage deployments -> Edit -> New version -> Deploy
 */
function _parseIsoDateOnly(val) {
  if (typeof val === "string" && /^\d{4}-\d{2}-\d{2}$/.test(val)) {
    var parts = val.split("-");
    return new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  }
  return val;
}

function doPost(e) {
  try {
    var payload = JSON.parse(e.postData.contents);
    var rows = payload.rows || [];
    var ss = payload.sheet_id
      ? SpreadsheetApp.openById(payload.sheet_id)
      : SpreadsheetApp.getActiveSpreadsheet();
    var sheet = ss.getSheets()[0];

    sheet.clearContents();
    if (rows.length > 0) {
      for (var r = 1; r < rows.length; r++) {
        rows[r][3] = _parseIsoDateOnly(rows[r][3]);
        rows[r][4] = _parseIsoDateOnly(rows[r][4]);
        if (rows[r].length >= 8) {
          rows[r][7] = _parseIsoDateOnly(rows[r][7]);
        }
      }
      sheet.getRange(1, 1, rows.length, rows[0].length).setValues(rows);
      sheet.getRange(1, 1, 1, rows[0].length).setFontWeight("bold");
      if (rows.length > 1) {
        sheet.getRange(2, 4, rows.length - 1, 2).setNumberFormat("yyyy-mm-dd");
        if (rows[0].length >= 8) {
          sheet.getRange(2, 8, rows.length - 1, 1).setNumberFormat("yyyy-mm-dd");
        }
        // Gắn công thức Trạng thái theo đúng locale của Spreadsheet (dấu ; cho vi_VN, dấu , cho en_US)
        var locale = (ss.getSpreadsheetLocale() || "").toLowerCase();
        var sep = locale.indexOf("en") === 0 ? "," : ";";
        var formulas = [];
        for (var rowIdx = 2; rowIdx <= rows.length; rowIdx++) {
          formulas.push([
            '=IF(E' + rowIdx + '=""' + sep + '"Mới"' + sep + 'IF(E' + rowIdx + '<TODAY()' + sep + '"Cũ"' + sep + '"Mới"))'
          ]);
        }
        sheet.getRange(2, 7, rows.length - 1, 1).setFormulas(formulas);
      }
      sheet.setFrozenRows(1);
    }

    return ContentService
      .createTextOutput(JSON.stringify({ ok: true, count: Math.max(0, rows.length - 1) }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService
      .createTextOutput(JSON.stringify({ ok: false, error: err.toString() }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}
