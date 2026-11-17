sap.ui.define([
    "sap/fe/test/JourneyRunner",
	"my/poreview/poreview/test/integration/pages/POLineItemsList",
	"my/poreview/poreview/test/integration/pages/POLineItemsObjectPage"
], function (JourneyRunner, POLineItemsList, POLineItemsObjectPage) {
    'use strict';

    var runner = new JourneyRunner({
        launchUrl: sap.ui.require.toUrl('my/poreview/poreview') + '/test/flp.html#app-preview',
        pages: {
			onThePOLineItemsList: POLineItemsList,
			onThePOLineItemsObjectPage: POLineItemsObjectPage
        },
        async: true
    });

    return runner;
});

