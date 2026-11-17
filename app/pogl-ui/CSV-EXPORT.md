# PO CSV download

The Purchase Orders table toolbar has a Download CSV button. It uses
`webapp/util/PoCsv.js` to download every row in `viewModel>/allFilteredItems`,
including rows on later table pages. It uses data already loaded by the page
and makes no extra S/4 request. An empty result shows a message instead of
downloading a header-only file.

The button is connected by these small changes in the existing UI files:

1. In `webapp/controller/Main.controller.js`, add
   `"com/ncs/fi/pogl/util/PoCsv"` to the `sap.ui.define` dependency list and
   add `PoCsv` at the matching position in the factory function arguments.
2. Add this method inside `Controller.extend(...)`:

   ```js
   onDownloadCsv: function () {
       var items = this.getView().getModel("viewModel")
           .getProperty("/allFilteredItems") || [];
       PoCsv.download(items, "purchase-orders.csv");
   },
   ```

3. In `webapp/view/Main.view.xml`, add this button to the Purchase Orders
   table's `<headerToolbar><Toolbar>` next to `tablePageInfo`:

   ```xml
   <Button text="Download CSV" icon="sap-icon://download"
       press=".onDownloadCsv" />
   ```

The table currently displays `CreationDate` in both the Creation Date and Last
Changed Date columns. The CSV mirrors that behavior. To export a real last
changed date, first map it from the OData response into `viewModel` and update
both the table binding and the CSV column's `field`.
