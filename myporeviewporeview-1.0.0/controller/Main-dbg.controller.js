sap.ui.define([
 "sap/ui/core/mvc/Controller",
 "sap/ui/model/odata/v4/ODataModel"
], function(Controller, ODataModel) {

 return Controller.extend("my.poreview.poreview.controller.Main", {

   onInit() {

     const oModel = new ODataModel({
       serviceUrl: "/odata/v4/po-review/",
       synchronizationMode: "None"
     });

     this.getView().setModel(oModel);

   },

   formatConfidenceState: function (confidence) {

        if (confidence === "HIGH") {
            return "Success";
        }

        if (confidence === "MEDIUM") {
            return "Warning";
        }

        if (confidence === "LOW") {
            return "Error";
        }

        return "None";
    },

   onSearch(oEvent){

     const value = oEvent.getParameter("newValue");

     const binding = this.byId("poTable").getBinding("items");

     const filter = new sap.ui.model.Filter(
       "POItemDescription",
       sap.ui.model.FilterOperator.Contains,
       value
     );

     binding.filter(value ? [filter] : []);

   }

 });

});