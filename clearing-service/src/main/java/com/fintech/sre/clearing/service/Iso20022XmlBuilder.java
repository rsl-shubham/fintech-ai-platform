package com.fintech.sre.clearing.service;

import com.fintech.sre.clearing.dto.ClearingTransactionItem;
import com.fintech.sre.clearing.dto.SubmitIso20022Request;
import org.springframework.stereotype.Component;

import java.math.RoundingMode;
import java.time.Instant;

/**
 * Generates ISO 20022 pacs.008.001.08 XML payloads with escaped fields.
 */
@Component
public class Iso20022XmlBuilder {

    public String buildPacs008(String msgId, SubmitIso20022Request request, Instant now) {
        StringBuilder sb = new StringBuilder();
        sb.append("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
        sb.append("<Document xmlns=\"urn:iso:std:iso:20022:tech:xsd:pacs.008.001.08\">\n");
        sb.append("  <FIToFICstmrCdtTrf>\n");
        sb.append("    <GrpHdr>\n");
        sb.append("      <MsgId>").append(escapeXml(msgId)).append("</MsgId>\n");
        sb.append("      <CreDtTm>").append(now.toString()).append("</CreDtTm>\n");
        sb.append("      <NbOfTxs>").append(request.transactions().size()).append("</NbOfTxs>\n");
        sb.append("      <CtrlSum>").append(request.declaredControlSum().setScale(2, RoundingMode.UNNECESSARY)).append("</CtrlSum>\n");
        sb.append("    </GrpHdr>\n");

        for (ClearingTransactionItem item : request.transactions()) {
            sb.append("    <CdtTrfTxInf>\n");
            sb.append("      <PmtId><EndToEndId>").append(escapeXml(item.endToEndId())).append("</EndToEndId></PmtId>\n");
            sb.append("      <IntrBkSttlmAmt Ccy=\"").append(escapeXml(request.currency())).append("\">")
                    .append(item.amount().setScale(2, RoundingMode.UNNECESSARY)).append("</IntrBkSttlmAmt>\n");
            if (request.debtorName() != null && !request.debtorName().isBlank()) {
                sb.append("      <Dbtr><Nm>").append(escapeXml(request.debtorName())).append("</Nm></Dbtr>\n");
            }
            if (request.debtorIban() != null && !request.debtorIban().isBlank()) {
                sb.append("      <DbtrAcct><Id><IBAN>").append(escapeXml(request.debtorIban())).append("</IBAN></Id></DbtrAcct>\n");
            }
            sb.append("      <CdtrAcct><Id><IBAN>").append(escapeXml(item.creditorIban())).append("</IBAN></Id></CdtrAcct>\n");
            sb.append("    </CdtTrfTxInf>\n");
        }

        sb.append("  </FIToFICstmrCdtTrf>\n");
        sb.append("</Document>");
        return sb.toString();
    }

    private String escapeXml(String value) {
        if (value == null) {
            return "";
        }
        return value.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\"", "&quot;")
                .replace("'", "&apos;");
    }
}
