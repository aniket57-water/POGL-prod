sap.ui.define([], function () {
    "use strict";

    // Keep these fields in the same order as the visible PO table columns.
    var COLUMNS = [
        { header: "PO No", field: "PurchasingDocument" },
        { header: "Item No", field: "Item" },
        { header: "CoCode", field: "CompanyCode" },
        { header: "PurchOrg", field: "PurchasingOrg" },
        { header: "PO Item Short Text", field: "ShortText" },
        { header: "PO Item Long Text", field: "POItemText" },
        { header: "Creation Date", field: "CreationDate", date: true },
        { header: "Last Changed Date", field: "CreationDate", date: true },
        { header: "Total Value", field: "LocalValue", currency: true },
        { header: "WBS Element", field: "WBSElement" },
        { header: "PO GL", field: "GLAccount" },
        { header: "AI Proposed GL", field: "AIPredictedGL" },
        { header: "Match", field: "Match", computed: true },
    ];

    function formatDate(value) {
        var text = String(value == null ? "" : value);
        return /^\d{8}$/.test(text)
            ? text.slice(6, 8) + "-" + text.slice(4, 6) + "-" + text.slice(0, 4)
            : text;
    }

    function escapeCell(value) {
        var text = String(value == null ? "" : value);
        // Spreadsheet programs may execute cells beginning with these characters.
        if (/^[\s]*[=+\-@]/.test(text)) {
            text = "'" + text;
        }
        return '"' + text.replace(/"/g, '""') + '"';
    }

    // Helper function to compute Match status (same logic as your formatter)
    function getMatchStatus(sGL, sAIGL) {
        var sPredicted = (sAIGL || "").toString().trim();
        if (!sPredicted) {
            return "Manual";
        }
        var sActual = (sGL || "").toString().trim();
        return sActual === sPredicted ? "Match" : "Mismatch";
    }

    function toCsv(items) {
        var lines = [COLUMNS.map(function (column) {
            return escapeCell(column.header);
        }).join(",")];

        (items || []).forEach(function (item) {
            lines.push(COLUMNS.map(function (column) {
                var value = item && item[column.field];
                // Handle computed fields
                if (column.computed && column.field === "Match") {
                    value = getMatchStatus(item.GLAccount, item.AIPredictedGL);
                } else if (column.date) {
                    value = formatDate(value);
                } else if (column.currency && value != null && value !== "") {
                    value = String(value) + (item.Currency ? " " + item.Currency : "");
                }

                return escapeCell(value);
            }).join(","));
        });

        return "\uFEFF" + lines.join("\r\n") + "\r\n";
    }

    function download(items, fileName) {
        var blob = new Blob([toCsv(items)], { type: "text/csv;charset=utf-8" });
        var url = URL.createObjectURL(blob);
        var link = document.createElement("a");
        link.href = url;
        link.download = fileName || "purchase-orders.csv";
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    }

    return {
        toCsv: toCsv,
        download: download
    };
});
