using { ZFI_CDSC_OPEN_PO_AI_PROP_CDS as aiPropAPI } from './external/ZFI_CDSC_OPEN_PO_AI_PROP_CDS.csn';

service POGLCapSrv @(path: '/odata/v4/pogl') {

  @readonly
  entity POItem as projection on aiPropAPI.ZFI_CDSC_OPEN_PO_AI_PROP;
  type DailyStat {
    date       : String;   // yyyyMMdd, so the existing formatDate() keeps working
    glMatch    : Integer;
    glMismatch : Integer;
    glManual   : Integer;
  }
  
  type RefreshStatus {
    jobId       : String;
    state       : String;
    page        : Integer;
    totalRows   : Integer;
    totalPosted : Integer;
    message     : String;
  }

  action actRefreshPOData() returns RefreshStatus;
  action getRefreshStatus(jobId: String) returns RefreshStatus;
}
