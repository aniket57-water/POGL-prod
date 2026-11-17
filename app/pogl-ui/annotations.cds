using POGLCapSrv as service from '../../srv/pogl-service';

annotate service.POItem with @(

  UI.LineItem: [

    { Value: PurchaseOrder,      Label: 'PO Number' },
    { Value: PurchaseOrderItem,  Label: 'Item No' },

    { Value: Vendor,             Label: 'Vendor' },
    { Value: POItemDescription,  Label: 'Line Item Text' },

    { Value: GLAcct,             Label: 'Current GL' },
    { Value: GLAcctDescription,  Label: 'GL Description' },

    { Value: WBSelement,         Label: 'Current WBS' },
    { Value: WBSDescription,     Label: 'WBS Description' },

    { Value: AIPredictedGL,      Label: 'AI Predicted GL' },
    { Value: AIPredictedGLDesc,  Label: 'AI GL Description' },

    { Value: AIPredictedWBS,     Label: 'AI Predicted WBS' },
    { Value: AIPredictedWBSDesc, Label: 'AI WBS Description' },

    {
      Value: AIConfidence,
      Label: 'Confidence',
      Criticality: {$edmJson: {$If: [
        {$Eq: [{$Path: 'AIConfidence'}, 'HIGH']}, 3,
        {$If: [
          {$Eq: [{$Path: 'AIConfidence'}, 'MEDIUM']}, 2, 1
        ]}
      ]}}
    },

    { Value: AIReasoning, Label: 'AI Reasoning' }

  ],

  UI.SelectionFields: [
    PurchaseOrder,
    Vendor,
    POItemDescription
  ]

);
