sap.ui.define([
    "sap/ui/core/mvc/Controller",
    "sap/ui/model/odata/v4/ODataModel",
    "sap/ui/model/json/JSONModel",
    "sap/m/MessageToast",
    "sap/m/MessageBox",
    "sap/ui/model/Filter",              
    "sap/ui/model/FilterOperator",
    "sap/ui/core/Fragment",
    "sap/ui/model/Sorter",
    "com/ncs/fi/pogl/util/PoCsv"
], function (Controller, ODataModel, JSONModel, MessageToast, MessageBox, Filter, FilterOperator, Fragment, Sorter, PoCsv) {

    var PAGE_SIZE = 15;

    return Controller.extend("com.ncs.fi.pogl.controller.Main", {

        onInit: function () {
            // const oDataModel = new ODataModel({
            //     serviceUrl: "/odata/v4/po-review/",
            //     synchronizationMode: "None"
            // });
            // this.getView().setModel(oDataModel);

            var oJMdlVw = new JSONModel({
                total: 0, 
                glMismatch: 0, 
                glMatch: 0, 
                glManuRevReq: 0, 
                lowConfidence: 0,
                AllDataChart: [],
                TodaysChartData: [],
                DailyChart: [],
                tablePage: 1,
                todayItems: [],
                allItems: [],
                pagedItems: [],
                kpiFilter: "",
                correctionsCount: 0,
                hasCorrections: false,
                refreshRunning: false,
                refreshButtonText: "Refresh",
                refreshStatusText: "Refresh AI predictions",
            });
            this.getView().setModel(oJMdlVw, "viewModel");

            this._loadAllItems();

            // const that = this;

            // // Try to refresh from AI service, but always load from DB after
            // const oAction = oDataModel.bindContext("/RefreshPOData(...)");
            // oAction.execute().then(function () {
            //     console.log("AI refresh successful");
            // }).catch(function (err) {
            //     console.warn("AI refresh skipped (Python service may be offline):", err.message);
            // }).finally(function() {
            //     // Always load from DB regardless of AI refresh result
            //     that._loadAllItems();
            // });
        },

        // Reads rows in chunks of 1000, so the server limit doesn't matter
        _fetchAllContexts: function (aFilters, aSorters, iMax) {
            var oBinding = this.getOwnerComponent().getModel().bindList("/POItem", null, aSorters, aFilters);
            var CHUNK = 1000;
            var all = [];

            function next(iStart) {
                return oBinding.requestContexts(iStart, CHUNK).then(function (aCtx) {
                    all = all.concat(aCtx);
                    if (aCtx.length < CHUNK || all.length >= iMax) {
                        return all;
                    }
                    return next(iStart + CHUNK);
                });
            }
            return next(0);
        },

        _loadAllItems: function () {
            var that = this;
            var oDataModel = this.getOwnerComponent().getModel();
            var oJMdlVw = this.getView().getModel("viewModel");

            var oDateFormat = sap.ui.core.format.DateFormat.getInstance({
                pattern: "yyyyMMdd"
            });
            var sToday = oDateFormat.format(new Date());

            var dSevenDaysAgo = new Date();
            dSevenDaysAgo.setDate(dSevenDaysAgo.getDate() - 7);
            var sSevenDaysAgo = oDateFormat.format(dSevenDaysAgo);

            console.log(`Loading data from ${sSevenDaysAgo} to ${sToday}`);

            // Update $filter to map to the new external property: Rundate
            // var oBinding = oDataModel.bindList("/POItem", null, null, [
            //     new Filter({
            //         filters: [
            //             new Filter("Rundate", FilterOperator.GE, sSevenDaysAgo),
            //             new Filter("Rundate", FilterOperator.LE, sToday)
            //         ],
            //         and: true
            //     })
            // ]);

            // oBinding.requestContexts(0, 9999)

            this._fetchAllContexts(
                [new Filter({
                    filters: [
                        new Filter("Rundate", FilterOperator.GE, sSevenDaysAgo),
                        new Filter("Rundate", FilterOperator.LE, sToday)
                    ],
                    and: true
                })],
                [new Sorter("Rundate", true), new Sorter("PurchaseOrder"), new Sorter("PurchaseOrderItem")],
                25000   // safety cap while we test
                ).then(function (contexts) {
                    // Map the new Gateway schema format back to our internal UI representation
                    var items = contexts.map(function (c) { 
                        var r = c.getObject();
                        return {
                            PurchasingDocument: r.PurchaseOrder,
                            Item: r.PurchaseOrderItem,
                            CompanyCode: r.CompanyCode,         // <-- mapped from backend Mashup
                            PurchasingOrg: r.PurchaseOrg,
                            Rundate: r.Rundate,
                            CreationDate: r.POCreateDate,
                            AICreationDate: r.Rundate, // Maps ZCREDATE
                            ShortText: r.ShortText,                  // Keep as "" per instructions
                            POItemText: r.POItemText || "",
                            TotalValue: r.POValue,
                            LocalValue: r.POValue,
                            Currency: r.POCurrency,
                            WBSElement: r.WBSElement,
                            ZLTKeyword: r.LTKeyword,
                            ZApplication: r.Application,
                            ZLicenceType: r.LicenceType,
                            GLAccount: r.GLAccount,
                            AIPredictedGL: r.ProposedGLAccount,
                            AIConfidence: "MEDIUM",         // Placeholder as property is absent in CDS
                            CorrectedGL: "",
                            _isEdited: false
                        };
                    });

                    // Sort by AICreationDate descending
                    items.sort(function(a, b) {
                        if(!a.AICreationDate || !b.AICreationDate) return 0;
                        return b.AICreationDate.localeCompare(a.AICreationDate);
                    });

                    oJMdlVw.setProperty("/masterItems", items);
                    oJMdlVw.setProperty("/hasLongText", items.some(function (i) { return !!i.POItemText; }));
                    console.log(items);

                    // todayItems → AICreationDate === today
                    var todayItems = items.filter(function (item) {
                        return item.Rundate === sToday;
                    });

                    console.log(todayItems)

                    // allItems → AICreationDate < today (last 7 days excluding today)
                    var allItems = items.filter(function (item) {
                        return item.AICreationDate < sToday;
                    });

                    console.log(allItems)

                    oJMdlVw.setProperty("/allItems", allItems);
                    oJMdlVw.setProperty("/todayItems", todayItems);
                    oJMdlVw.setProperty("/correctionsCount", 0);
                    oJMdlVw.setProperty("/hasCorrections", false);
                    
                    that._updateKPIs();
                    that._updateCharts();
                    that._applyFilters();
                })
                .catch(function (err) {
                    // without this a failed read just left the tables empty with no message
                    console.log("error loading POItem ", err);
                    sap.m.MessageBox.error("Could not load PO items: " + (err && err.message ? err.message : err));
                });
        },

        onRefreshAI: function () {
            const oView = this.getView();
            const oDataModel = this.getOwnerComponent().getModel();
            const that = this;

            if (this.getView().getModel("viewModel").getProperty("/hasCorrections")) {
                MessageBox.confirm(
                    "You have unsaved GL corrections. Refreshing will discard them. Continue?",
                    {
                        onClose: function (sAction) {
                            if (sAction === MessageBox.Action.OK) {
                                that._doRefreshAI();
                            }
                        }
                    }
                );
                return;
            } else {
                this._doRefreshAI();
            }
        },

        _doRefreshAI: function () {
            const oView = this.getView();
            const oDataModel = this.getOwnerComponent().getModel();
            const that = this;

            oView.setBusy(true);
            const oAction = oDataModel.bindContext("/actRefreshPOData(...)");
            oAction.execute().then(function () {
                return oAction.getBoundContext().requestObject();
            }).then(function (status) {
                if (!status || !status.jobId) {
                    throw new Error("Refresh did not return a job ID.");
                }
                that._refreshJobId = status.jobId;
                that._showRefreshStatus(status);
                MessageToast.show("Refresh started. You can continue using the app.");
                that._pollRefreshStatus(status.jobId);
            }).catch(function (err) {
                console.error("Could not start refresh:", err);
                MessageBox.error("Could not start refresh: " + err.message);
            }).finally(function() {
                oView.setBusy(false);
            });
        },

        _showRefreshStatus: function (status) {
            const model = this.getView().getModel("viewModel");
            const running = status.state === "QUEUED" || status.state === "RUNNING";
            model.setProperty("/refreshRunning", running);
            model.setProperty("/refreshButtonText", running ? "Refreshing" : "Refresh");
            model.setProperty("/refreshStatusText", status.message || status.state);
        },

        _pollRefreshStatus: function (jobId) {
            const that = this;
            const action = this.getOwnerComponent().getModel().bindContext("/getRefreshStatus(...)");
            action.setParameter("jobId", jobId);
            action.execute().then(function () {
                return action.getBoundContext().requestObject();
            }).then(function (status) {
                that._showRefreshStatus(status);
                if (status.state === "COMPLETED") {
                    that._refreshJobId = null;
                    MessageToast.show(status.message);
                    that._loadAllItems();
                } else if (status.state === "FAILED") {
                    that._refreshJobId = null;
                    MessageBox.error("Refresh failed: " + status.message);
                } else {
                    that._refreshPollTimer = setTimeout(function () {
                        that._pollRefreshStatus(jobId);
                    }, 5000);
                }
            }).catch(function (error) {
                that._refreshJobId = null;
                that._showRefreshStatus({ state: "FAILED", message: error.message });
                MessageBox.error("Could not check refresh status: " + error.message);
            });
        },

        onExit: function () {
            clearTimeout(this._refreshPollTimer);
        },

        _updateKPIs: function () {
            var oJMdlVw = this.getView().getModel("viewModel");
            var todayItems = oJMdlVw.getProperty("/todayItems");

            var glMismatch = todayItems.filter(function (i) {
                if (!i.AIPredictedGL) return false;
                // Field names updated to GLAccount (Actual) vs AIPredictedGL
                if (!i.GLAccount || i.GLAccount.trim() === "") return true;
                return i.GLAccount.trim() !== i.AIPredictedGL.trim();
            }).length;

            var glMatch = todayItems.filter(function (i) {
                if (!i.AIPredictedGL || !i.GLAccount) return false;
                return i.GLAccount.trim() === i.AIPredictedGL.trim();
            }).length;

            var glManuRevReq = todayItems.filter(function (i) {
                if (!i.AIPredictedGL) return true;
            }).length;

            var lowConfidence = todayItems.filter(function (i) {
                return i.AIConfidence === "LOW";
            }).length;

            oJMdlVw.setProperty("/total",         todayItems.length);
            oJMdlVw.setProperty("/glMismatch",    glMismatch);
            oJMdlVw.setProperty("/glMatch", glMatch);
            oJMdlVw.setProperty("/glManuRevReq", glManuRevReq);
            oJMdlVw.setProperty("/lowConfidence", lowConfidence);
        },

        _updateCharts: function () {
            var oJMdlVw = this.getView().getModel("viewModel");
            var items = oJMdlVw.getProperty("/allItems");
            var todayItems = oJMdlVw.getProperty("/todayItems");

            var categoryMap = {};
            items.forEach(function (i) {
                var cat = i.ShortText || "Unknown";
                if (!categoryMap[cat]) categoryMap[cat] = { category: cat, glMismatch: 0 };
                if (i.AIPredictedGL && (!i.GLAccount || i.GLAccount.trim() !== i.AIPredictedGL.trim())) {
                    categoryMap[cat].glMismatch++;
                }
            });
            
            var AllDataChart = Object.values(categoryMap)
                .sort((a, b) => b.glMismatch - a.glMismatch)
                .slice(0, 8);

            function formatDate(dateStr) {
                if (!dateStr || dateStr.length !== 8) return dateStr;
                var months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
                var day   = dateStr.substring(6, 8);
                var month = parseInt(dateStr.substring(4, 6)) - 1;
                var year  = dateStr.substring(2, 4); // last 2 digits
                return day + " " + months[month] + " " + year;
            }
            
            var dateMap = {};
            items.forEach(function (i) {
                var date = i.AICreationDate || "Unknown";
                if (!dateMap[date]) {
                    dateMap[date] = { date: date, glMatch: 0, glMismatch: 0, glManual: 0 };
                }
                if (!i.AIPredictedGL) {
                    dateMap[date].glManual++;
                } else if (i.GLAccount && i.GLAccount.trim() === i.AIPredictedGL.trim()) {
                    dateMap[date].glMatch++;
                } else {
                    dateMap[date].glMismatch++;
                }
            });

            // var DailyChart = Object.values(dateMap)
            //     .sort((a, b) => a.date.localeCompare(b.date))
            //     .slice(-7)
            //     .map(function(d) {
            //         return {
            //             date:       formatDate(d.date),
            //             glMatch:    d.glMatch,
            //             glMismatch: d.glMismatch,
            //             glManual:   d.glManual
            //         };
            //     });

            var DailyChart = [];
            let today = new Date();

            for(let i = 7; i >= 1; i--) {
                let d = new Date(today);
                d.setDate(d.getDate() - i);

                let yyyy = d.getFullYear();
                let mm = String(d.getMonth() + 1).padStart(2, '0');
                let dd = String(d.getDate()).padStart(2, '0');
                let key = `${yyyy}${mm}${dd}`;

                let data = dateMap[key] || { glMatch: 0, glMismatch: 0, glManual: 0 };

                DailyChart.push({
                    date: formatDate(key),
                    glMatch: data.glMatch,
                    glMismatch: data.glMismatch,
                    glManual: data.glManual
                });
            }

            console.log(DailyChart)
            oJMdlVw.setProperty("/AllDataChart", AllDataChart);
            oJMdlVw.setProperty("/DailyChart", DailyChart);

            oJMdlVw.setProperty("/TodaysChartData", [
                { label: "Match",   count: oJMdlVw.getProperty("/glMatch"),   color: "#2ECC71" },
                { label: "Mismatch",    count: oJMdlVw.getProperty("/glMismatch"),    color: "#E74C3C" },
                { label: "Manual", count: oJMdlVw.getProperty("/glManuRevReq"), color: "#F39C12" }                
            ]);

        },

_applyFilters: function () {
            var oJMdlVw = this.getView().getModel("viewModel");
            var items = oJMdlVw.getProperty("/todayItems") || []; 
            var oView = this.getView();
            var kpiFilter = oJMdlVw.getProperty("/kpiFilter");

            var search = oView.byId("filterSearch") ? oView.byId("filterSearch").getValue().toLowerCase() : "";
            var ccFilter = oView.byId("filterCC") ? oView.byId("filterCC").getValue().toLowerCase() : "";
            var orgFilter = oView.byId("filterOrg") ? oView.byId("filterOrg").getValue().toLowerCase() : "";
            
            // Gets the exact date string in 'yyyyMMdd' format
            var dateFilter = oView.byId("filterDate") ? oView.byId("filterDate").getValue() : ""; 

            var filtered = items.filter(function (i) {
                // 1. Text Search
                if (search && !i.PurchasingDocument.toLowerCase().includes(search) && !i.Item.toLowerCase().includes(search)) return false;
                
                // 2. Company Code & Purch Org
                if (ccFilter && (!i.CompanyCode || !i.CompanyCode.toLowerCase().includes(ccFilter))) return false;
                if (orgFilter && (!i.PurchasingOrg || !i.PurchasingOrg.toLowerCase().includes(orgFilter))) return false;
                
                // 3. Exact Date Filter Logic
                // If the user selected a date, only show items matching that exact Creation Date
                if (dateFilter && i.AICreationDate !== dateFilter) return false;
                
                // 4. KPI Status Logic
                if (kpiFilter === "MATCH" && (!i.GLAccount || i.GLAccount.trim() !== i.AIPredictedGL.trim())) return false;
                if (kpiFilter === "MISMATCH" && (!i.GLAccount || !i.AIPredictedGL || i.GLAccount.trim() === i.AIPredictedGL.trim())) return false;
                if (kpiFilter === "MANUAL" && i.AIPredictedGL) return false;

                return true;
            });

            oJMdlVw.setProperty("/allFilteredItems", filtered);
            oJMdlVw.setProperty("/tablePage", 1);
            this._refreshPage(filtered);
        },

        _refreshPage: function (filtered) {
            var oJMdlVw = this.getView().getModel("viewModel");
            filtered       = filtered || oJMdlVw.getProperty("/allFilteredItems") || [];
            var page       = oJMdlVw.getProperty("/tablePage");
            var maxPage    = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
            var start      = (page - 1) * PAGE_SIZE;
            var paged      = filtered.slice(start, start + PAGE_SIZE);

            oJMdlVw.setProperty("/pagedItems", paged);
            this.getView().byId("tablePageInfo").setText(
                "Page " + page + " of " + maxPage + " (" + filtered.length + " records)"
            );
            this.getView().byId("tablePrev").setEnabled(page > 1);
            this.getView().byId("tableNext").setEnabled(page < maxPage);
        },

        onDownloadCsv: function () {
            var items = this.getView().getModel("viewModel").getProperty("/allFilteredItems") || [];
            if (!items.length) {
                MessageToast.show("No purchase orders to download.");
                return;
            }
            PoCsv.download(items, "purchase-orders.csv");
        },

        onTablePrev: function () {
            var oJMdlVw = this.getView().getModel("viewModel");
            var page = oJMdlVw.getProperty("/tablePage");
            if (page > 1) {
                oJMdlVw.setProperty("/tablePage", page - 1);
                this._refreshPage();
            }
        },

        onTableNext: function () {
            var oJMdlVw = this.getView().getModel("viewModel");
            var page = oJMdlVw.getProperty("/tablePage");
            var filtered = oJMdlVw.getProperty("/allFilteredItems") || [];
            var maxPage = Math.ceil(filtered.length / PAGE_SIZE);
            if (page < maxPage) {
                oJMdlVw.setProperty("/tablePage", page + 1);
                this._refreshPage();
            }
        },

        onFilterChange: function () {
            this._applyFilters();
        },

        onGLMatchPress: function (oEvent) {
            var oButton = oEvent.getSource(),
                oView = this.getView(),
                oContext = oButton.getBindingContext("viewModel");
            
            // Create QuickView if it doesn't exist
            if (!this._pQuickView) {
                this._pQuickView = Fragment.load({
                    id: oView.getId(),
                    name: "com.ncs.fi.pogl.view.GLDetailsQuickView", // Change to your actual path
                    controller: this
                }).then(function (oQuickView) {
                    console.log("fragment loaded")
                    oView.addDependent(oQuickView);
                    return oQuickView;
                });
            }

            this._pQuickView.then(function (oQuickView) {
                oQuickView.setBindingContext(oContext, "viewModel"); // Bind row data
                oQuickView.setPlacement(sap.m.PlacementType.Auto);
                oQuickView.openBy(oButton); // Open next to the button
            });
        },

        onKpiPress: function (oEvent) {
            var oSource = oEvent.getSource();
            // GenericTile uses getHeader() instead of getTitle()
            var sTitle = oSource.getHeader(); 

            var map = {
                "GL MATCH": "MATCH",
                "GL MISMATCH": "MISMATCH",
                "GL Manual Review Required": "MANUAL",
                "TOTAL POs": ""
            };

            var sKpiType = map[sTitle] || "";
            console.log("KPI:", sKpiType);

            var oViewModel = this.getView().getModel("viewModel");
            var currentFilter = oViewModel.getProperty("/kpiFilter");

            // if (currentFilter === sKpiType) {
            //     oViewModel.setProperty("/kpiFilter", ""); // clear filter
            // } else {
                oViewModel.setProperty("/kpiFilter", sKpiType);
            // }

            this._applyFilters();
        },

        // ── GL Correction Handling ──────────────────────────────────
 
        /**
         * Fires on every change of the "Corrected GL" input.
         * Marks the row as edited (drives the row highlight + "Edited" chip)
         * whenever the reviewer has typed something different from the
         * AI-proposed value, and keeps a running count for the Save button.
         */

        onGLCorrectionChange: function (oEvent) {
            var oInput = oEvent.getSource();
            var oContext = oInput.getBindingContext("viewModel");
            if (!oContext) return;
 
            var oItem = oContext.getObject();
            var sNewVal = (oEvent.getParameter("value") || "").trim();
 
            var bEdited = sNewVal !== "" && sNewVal !== (oItem.AIPredictedGL || "").trim();
 
            oContext.getModel().setProperty(oContext.getPath() + "/CorrectedGL", sNewVal);
            oContext.getModel().setProperty(oContext.getPath() + "/_isEdited", bEdited);
 
            this._updateCorrectionsCount();
        },

        _updateCorrectionsCount: function () {
            var oJMdlVw = this.getView().getModel("viewModel");
            var todayItems = oJMdlVw.getProperty("/todayItems") || [];
            var count = todayItems.filter(function (i) { return i._isEdited; }).length;
 
            oJMdlVw.setProperty("/correctionsCount", count);
            oJMdlVw.setProperty("/hasCorrections", count > 0);
        },

        /**
         * Batches every edited row into a single payload and saves them together.
         *
         * NOTE: The backend save endpoint doesn't exist yet. This builds the
         * exact payload shape you'll need and stubs the network call so the
         * UI flow (confirm → busy state → success/reset) is fully wired up.
         * Swap the TODO block below for the real call once the endpoint is ready.
         */

        onSaveCorrections: function () {
            var that = this;
            var oJMdlVw = this.getView().getModel("viewModel");
            var todayItems = oJMdlVw.getProperty("/todayItems") || [];
 
            var aCorrections = todayItems
                .filter(function (i) { return i._isEdited; })
                .map(function (i) {
                    return {
                        PurchasingDocument: i.PurchasingDocument,
                        Item: i.Item,
                        PreviousGL: i.GLAccount,
                        AIPredictedGL: i.AIPredictedGL,
                        CorrectedGL: i.CorrectedGL
                    };
                });
 
            if (aCorrections.length === 0) {
                MessageToast.show("No corrections to save.");
                return;
            }
 
            MessageBox.confirm(
                "Save " + aCorrections.length + " GL correction(s)?",
                {
                    onClose: function (sAction) {
                        if (sAction !== MessageBox.Action.OK) return;
                        that._saveCorrections(aCorrections);
                    }
                }
            );
        },

        _saveCorrections: function (aCorrections) {
            var that = this;
            var oView = this.getView();
            var oJMdlVw = oView.getModel("viewModel");
 
            oView.setBusy(true);
 
            // ── TODO: replace with the real save call once the endpoint exists ──
            // var oDataModel = this.getOwnerComponent().getModel();
            // var oAction = oDataModel.bindContext("/SaveGLCorrections(...)");
            // oAction.setParameter("corrections", aCorrections);
            // oAction.execute()
            //     .then(function () { that._onSaveSuccess(aCorrections); })
            //     .catch(function (err) {
            //         MessageBox.error("Failed to save corrections: " + err.message);
            //     })
            //     .finally(function () { oView.setBusy(false); });
 
            console.log("Corrections payload ready for save endpoint:", aCorrections);
 
            setTimeout(function () {
                oView.setBusy(false);
                that._onSaveSuccess(aCorrections);
            }, 600);
            // ── end stub ──
        },

        _saveCorrections: function (aCorrections) {
            var that = this;
            var oView = this.getView();
            var oJMdlVw = oView.getModel("viewModel");
 
            oView.setBusy(true);
 
            // ── TODO: replace with the real save call once the endpoint exists ──
            // var oDataModel = this.getOwnerComponent().getModel();
            // var oAction = oDataModel.bindContext("/SaveGLCorrections(...)");
            // oAction.setParameter("corrections", aCorrections);
            // oAction.execute()
            //     .then(function () { that._onSaveSuccess(aCorrections); })
            //     .catch(function (err) {
            //         MessageBox.error("Failed to save corrections: " + err.message);
            //     })
            //     .finally(function () { oView.setBusy(false); });
 
            console.log("Corrections payload ready for save endpoint:", aCorrections);
 
            setTimeout(function () {
                oView.setBusy(false);
                that._onSaveSuccess(aCorrections);
            }, 600);
            // ── end stub ──
        },
 
        _onSaveSuccess: function (aCorrections) {
            var oJMdlVw = this.getView().getModel("viewModel");
            var todayItems = oJMdlVw.getProperty("/todayItems") || [];
 
            // Reset edited state now that corrections are "saved"
            todayItems.forEach(function (i) {
                if (i._isEdited) {
                    i.GLAccount = i.CorrectedGL; // reflect the correction as the new PO GL
                    i._isEdited = false;
                    i.CorrectedGL = "";
                }
            });
 
            oJMdlVw.setProperty("/todayItems", todayItems);
            this._updateKPIs();
            this._updateCharts();
            this._applyFilters();
            this._updateCorrectionsCount();
 
            MessageToast.show(aCorrections.length + " correction(s) staged (save endpoint pending).");
        },

        // ── Formatters ───────────────────────────────────────────────
        formatConfidenceState: function (confidence) {
            const map = { "HIGH": "Success", "MEDIUM": "Warning", "LOW": "Error" };
            return map[confidence] || "None";
        },

        formatMismatch: function (actual, predicted) {
            if (!actual || !predicted) return "None";
            return actual.trim() !== predicted.trim() ? "Error" : "Success";
        },

        formatGLMatchText: function(GLAccount, predicted) {
            if (!GLAccount || !predicted) return "Manual Review Required";
            return GLAccount.trim() === predicted.trim() ? "✔ Match" : "✘ Mismatch";
        },

        formatGLMatchType: function (actual, predicted) {
            if (!actual || !predicted) return "Default";
            return actual.trim() === predicted.trim() ? "Accept" : "Reject";
        },

        formatActionEnabled: function (actual, predicted) {
            try {
                // Disable if GL matches
                if (!predicted) return false;
                if (actual && actual.trim() === predicted.trim()) return false;
                return true; // Enable only if mismatch
            } catch (e) {
                console.error("formatActionEnabled error:", e);
                return false;
            }
        },

        _getMatchStatus: function (sGL, sAIGL) {
            const sPredicted = (sAIGL || "").toString().trim();
            if (!sPredicted) {
                return "Manual";
            }
            const sActual = (sGL || "").toString().trim();
            return sActual === sPredicted ? "Match" : "Mismatch";
        },

        formatMatchText: function (sGL, sAIGL) {
            return this._getMatchStatus(sGL, sAIGL);
        },

        formatMatchState: function (sGL, sAIGL) {
            switch (this._getMatchStatus(sGL, sAIGL)) {
                case "Match":    return "Success";
                case "Mismatch": return "Error";
                default:         return "None";   // Manual
            }
        }
    });
});
