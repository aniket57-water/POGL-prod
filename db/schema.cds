using { managed } from '@sap/cds/common';

namespace com.ncs.fi.pogl;

@cds.persistence.exists
@cds.persistence.name: 'po_schema.gl_corrections'
entity GLCorrections {
    key po_shorttext : String;   // Postgres `text`, no fixed length
        gl_code      : String(20);
        corrected_at : Timestamp;      // defaults to now() at the DB level already
}

entity POItem: managed {
    key PurchasingDocument  : String(20);
    key Item                : String(10);
    key AICreationDate      : String(20);

    // PO fields from OData
    CreationDate            : String(20);
    CompanyCode             : String(10);
    Vendor                  : String(20);
    ShortText               : String(100);
    Plant                   : String(10);
    GLAccount               : String(20);   // Current GL
    TotalValue               : String(20);
    Currency                : String(5);
    LocalValue               : String(20);
    WBSElement               : String(30);
    Project_Type            : String(20);
    Ownership_Type          : String(30);
    POItemText              : String(500);

    // AI Classification Fields
    ZLTKeyword               : String(30);
    ZApplication             : String(50);
    ZLicenceType             : String(20);

    // AI Prediction Fields
    AIPredictedGL             : String(20);
    AIPredictedGLDesc        : String(100);
    AIConfidence              : String(10);
    AIReasoning              : String(1000);
    AISource                : String(10)    default 'LLM';
    Status                   : String(20)    default 'Pending';
}

// entity OpenPO {

//   key PurchaseOrder        : String(20);
//   key PurchaseOrderItem    : String(10);

//   CompanyCode              : String(4);
//   PurchaseDocCategory      : String(2);
//   CreationDate             : Date;
//   DocType                  : String(4);
//   Vendor                   : String(20);
//   Material                 : String(40);
//   POItemDescription        : String(255);
//   Plant                    : String(10);

//   GLAcct                   : String(10);
//   GLAcctDescription        : String(100);

//   WBSelement               : String(24);
//   WBSDescription           : String(100);

//   OrdQty                   : Decimal(15,3);
//   UoM                      : String(5);
//   GRQty                    : Decimal(15,3);
//   IRQty                    : Decimal(15,3);

//   POHeaderText             : String(255);

//   // --- AI Predicted Fields ---
//   AIPredictedGL            : String(100);
//   AIPredictedGLDesc        : String(100);
//   AIPredictedWBS           : String(100);
//   AIPredictedWBSDesc       : String(100);
//   AIConfidence             : String(10);
//   AIReasoning              : String(500);
//   AISource                 : String(10);  // LLM
//   Status                   : String(20) default 'Pending';

//   LastUpdatedAt : Timestamp @cds.on.update : $now;
// }
