"""Protocol constant tables (HCI / L2CAP / ATT / SMP).

Coverage is pragmatic but code-accurate: the BR/EDR and LE command sets match
the Bluetooth Core 5.4 assignments used by AOSP Android 14, events and LE
subevents are complete through Core 5.4, and ATT/SMP/L2CAP signaling spaces
are small enough to list fully.  Unknown codes fall back to hex labels, so a
missing name never breaks decoding or search.

Sources:
* Bluetooth Core Specification 5.4, Vol 4 Part E (HCI), Vol 3 Part A (L2CAP),
  Part F (ATT), Part H (SMP).
* AOSP packages/modules/Bluetooth system/gd/hci/hci_packets.pdl (Android 14).
* Wireshark packet-bthci_cmd.c / packet-bthci_evt.c / packet-btl2cap.c.
* BlueZ lib/bluetooth/hci.h.
"""
from __future__ import annotations

import struct
from typing import Dict, Tuple

from ..model.enums import PacketCategory

OGF_NAMES = {
    0x00: "No Operation",
    0x01: "Link Control",
    0x02: "Link Policy",
    0x03: "Host Controller & Baseband",
    0x04: "Informational Parameters",
    0x05: "Status Parameters",
    0x06: "Testing",
    0x08: "LE Controller",
    0x3E: "Reserved / Bluetooth Logo Testing",
    0x3F: "Vendor-Specific",
}


def split_opcode(opcode: int) -> Tuple[int, int]:
    return (opcode >> 10) & 0x3F, opcode & 0x03FF


def ogf_name(ogf: int) -> str:
    return OGF_NAMES.get(ogf, "OGF 0x%02X" % ogf)


# HCI commands: opcode = (OGF << 10) | OCF.  Little-endian on the wire.
COMMANDS = {
    # Link Control (0x04xx)
    0x0401: "Inquiry",
    0x0402: "Inquiry Cancel",
    0x0405: "Create Connection",
    0x0406: "Disconnect",
    0x0408: "Create Connection Cancel",
    0x0409: "Accept Connection Request",
    0x040A: "Reject Connection Request",
    0x040B: "Link Key Request Reply",
    0x040C: "Link Key Request Negative Reply",
    0x040D: "PIN Code Request Reply",
    0x040E: "PIN Code Request Negative Reply",
    0x040F: "Change Connection Packet Type",
    0x0411: "Authentication Requested",
    0x0413: "Set Connection Encryption",
    0x0415: "Change Connection Link Key",
    0x0417: "Link Key Selection (Central Link Key)",
    0x0419: "Remote Name Request",
    0x041A: "Remote Name Request Cancel",
    0x041B: "Read Remote Supported Features",
    0x041C: "Read Remote Extended Features",
    0x041D: "Read Remote Version Information",
    0x041F: "Read Clock Offset",
    0x0420: "Read LMP Handle",
    0x0428: "Setup Synchronous Connection",
    0x0429: "Accept Synchronous Connection",
    0x042A: "Reject Synchronous Connection",
    0x042B: "IO Capability Request Reply",
    0x042C: "User Confirmation Request Reply",
    0x042D: "User Confirmation Request Negative Reply",
    0x042E: "User Passkey Request Reply",
    0x042F: "User Passkey Request Negative Reply",
    0x0430: "Remote OOB Data Request Reply",
    0x0433: "Remote OOB Data Request Negative Reply",
    0x0434: "IO Capability Request Negative Reply",
    0x043D: "Enhanced Setup Synchronous Connection",
    0x043E: "Enhanced Accept Synchronous Connection",
    0x0445: "Remote OOB Extended Data Request Reply",
    # Link Policy (0x08xx)
    0x0801: "Hold Mode",
    0x0803: "Sniff Mode",
    0x0804: "Exit Sniff Mode",
    0x0807: "QoS Setup",
    0x0809: "Role Discovery",
    0x080B: "Switch Role",
    0x080C: "Read Link Policy Settings",
    0x080D: "Write Link Policy Settings",
    0x080E: "Read Default Link Policy Settings",
    0x080F: "Write Default Link Policy Settings",
    0x0810: "Flow Specification",
    0x0811: "Sniff Subrating",
    # Controller & Baseband (0x0Cxx)
    0x0C01: "Set Event Mask",
    0x0C03: "Reset",
    0x0C05: "Set Event Filter",
    0x0C08: "Flush",
    0x0C09: "Read PIN Type",
    0x0C0A: "Write PIN Type",
    0x0C0D: "Read Stored Link Key",
    0x0C11: "Write Stored Link Key",
    0x0C12: "Delete Stored Link Key",
    0x0C13: "Write Local Name",
    0x0C14: "Read Local Name",
    0x0C15: "Read Connection Accept Timeout",
    0x0C16: "Write Connection Accept Timeout",
    0x0C17: "Read Page Timeout",
    0x0C18: "Write Page Timeout",
    0x0C19: "Read Scan Enable",
    0x0C1A: "Write Scan Enable",
    0x0C23: "Read Class of Device",
    0x0C24: "Write Class of Device",
    0x0C25: "Read Voice Setting",
    0x0C26: "Write Voice Setting",
    0x0C2D: "Read Transmit Power Level",
    0x0C31: "Set Controller To Host Flow Control",
    0x0C33: "Host Buffer Size",
    0x0C35: "Host Number Of Completed Packets",
    0x0C36: "Read Link Supervision Timeout",
    0x0C37: "Write Link Supervision Timeout",
    0x0C52: "Write Extended Inquiry Response",
    0x0C53: "Refresh Encryption Key",
    0x0C55: "Read Simple Pairing Mode",
    0x0C56: "Write Simple Pairing Mode",
    0x0C57: "Read Local OOB Data",
    0x0C5B: "Write Default Erroneous Data Reporting",
    0x0C5F: "Enhanced Flush",
    0x0C60: "Send Keypress Notification",
    0x0C63: "Set Event Mask Page 2",
    0x0C6D: "Write LE Host Support",
    0x0C7A: "Write Secure Connections Host Support",
    0x0C7C: "Write Authentication Payload Timeout",
    0x0C84: "Set Minimum Encryption Key Size",
    # Informational Parameters (0x10xx)
    0x1001: "Read Local Version Information",
    0x1002: "Read Local Supported Commands",
    0x1003: "Read Local Supported Features",
    0x1004: "Read Local Extended Features",
    0x1005: "Read Buffer Size",
    0x1009: "Read BD_ADDR",
    0x100A: "Read Data Block Size",
    0x100B: "Read Local Supported Codecs v1",
    0x100D: "Read Local Supported Codecs v2",
    # Status Parameters (0x14xx)
    0x1401: "Read Failed Contact Counter",
    0x1402: "Reset Failed Contact Counter",
    0x1403: "Read Link Quality",
    0x1405: "Read RSSI",
    0x1406: "Read AFH Channel Map",
    0x1407: "Read Clock",
    0x1408: "Read Encryption Key Size",
    # Testing (0x18xx)
    0x1801: "Read Loopback Mode",
    0x1802: "Write Loopback Mode",
    0x1803: "Enable Device Under Test Mode",
    0x1804: "Write Simple Pairing Debug Mode",
    # LE Controller (0x20xx) - Android 14 set through 0x207E
    0x2001: "LE Set Event Mask",
    0x2002: "LE Read Buffer Size v1",
    0x2003: "LE Read Local Supported Features",
    0x2005: "LE Set Random Address",
    0x2006: "LE Set Advertising Parameters",
    0x2007: "LE Read Advertising Physical Channel TX Power",
    0x2008: "LE Set Advertising Data",
    0x2009: "LE Set Scan Response Data",
    0x200A: "LE Set Advertising Enable",
    0x200B: "LE Set Scan Parameters",
    0x200C: "LE Set Scan Enable",
    0x200D: "LE Create Connection",
    0x200E: "LE Create Connection Cancel",
    0x200F: "LE Read Filter Accept List Size",
    0x2010: "LE Clear Filter Accept List",
    0x2011: "LE Add Device To Filter Accept List",
    0x2012: "LE Remove Device From Filter Accept List",
    0x2013: "LE Connection Update",
    0x2014: "LE Set Host Channel Classification",
    0x2015: "LE Read Channel Map",
    0x2016: "LE Read Remote Features",
    0x2017: "LE Encrypt",
    0x2018: "LE Rand",
    0x2019: "LE Start Encryption",
    0x201A: "LE Long Term Key Request Reply",
    0x201B: "LE Long Term Key Request Negative Reply",
    0x201C: "LE Read Supported States",
    0x201D: "LE Receiver Test v1",
    0x201E: "LE Transmitter Test v1",
    0x201F: "LE Test End",
    0x2020: "LE Remote Connection Parameter Request Reply",
    0x2021: "LE Remote Connection Parameter Request Negative Reply",
    0x2022: "LE Set Data Length",
    0x2023: "LE Read Suggested Default Data Length",
    0x2024: "LE Write Suggested Default Data Length",
    0x2025: "LE Read Local P-256 Public Key",
    0x2026: "LE Generate DHKey v1",
    0x2027: "LE Add Device To Resolving List",
    0x2028: "LE Remove Device From Resolving List",
    0x2029: "LE Clear Resolving List",
    0x202A: "LE Read Resolving List Size",
    0x202B: "LE Read Peer Resolvable Address",
    0x202C: "LE Read Local Resolvable Address",
    0x202D: "LE Set Address Resolution Enable",
    0x202E: "LE Set Resolvable Private Address Timeout",
    0x202F: "LE Read Maximum Data Length",
    0x2030: "LE Read PHY",
    0x2031: "LE Set Default PHY",
    0x2032: "LE Set PHY",
    0x2033: "LE Receiver Test v2",
    0x2034: "LE Transmitter Test v2",
    0x2035: "LE Set Advertising Set Random Address",
    0x2036: "LE Set Extended Advertising Parameters",
    0x2037: "LE Set Extended Advertising Data",
    0x2038: "LE Set Extended Scan Response Data",
    0x2039: "LE Set Extended Advertising Enable",
    0x203A: "LE Read Maximum Advertising Data Length",
    0x203B: "LE Read Number Of Supported Advertising Sets",
    0x203C: "LE Remove Advertising Set",
    0x203D: "LE Clear Advertising Sets",
    0x203E: "LE Set Periodic Advertising Parameters",
    0x203F: "LE Set Periodic Advertising Data",
    0x2040: "LE Set Periodic Advertising Enable",
    0x2041: "LE Set Extended Scan Parameters",
    0x2042: "LE Set Extended Scan Enable",
    0x2043: "LE Extended Create Connection",
    0x2044: "LE Periodic Advertising Create Sync",
    0x2045: "LE Periodic Advertising Create Sync Cancel",
    0x2046: "LE Periodic Advertising Terminate Sync",
    0x2047: "LE Add Device To Periodic Advertiser List",
    0x2048: "LE Remove Device From Periodic Advertiser List",
    0x2049: "LE Clear Periodic Advertiser List",
    0x204A: "LE Read Periodic Advertiser List Size",
    0x204B: "LE Read Transmit Power",
    0x204C: "LE Read RF Path Compensation Power",
    0x204D: "LE Write RF Path Compensation Power",
    0x204E: "LE Set Privacy Mode",
    0x204F: "LE Receiver Test v3",
    0x2050: "LE Transmitter Test v3",
    0x2051: "LE Set Connectionless CTE Transmit Parameters",
    0x2052: "LE Set Connectionless CTE Transmit Enable",
    0x2053: "LE Set Connectionless IQ Sampling Enable",
    0x2054: "LE Set Connection CTE Receive Parameters",
    0x2055: "LE Set Connection CTE Transmit Parameters",
    0x2056: "LE Connection CTE Request Enable",
    0x2057: "LE Connection CTE Response Enable",
    0x2058: "LE Read Antenna Information",
    0x2059: "LE Set Periodic Advertising Receive Enable",
    0x205A: "LE Periodic Advertising Sync Transfer",
    0x205B: "LE Periodic Advertising Set Info Transfer",
    0x205C: "LE Set Periodic Advertising Sync Transfer Parameters",
    0x205D: "LE Set Default Periodic Advertising Sync Transfer Parameters",
    0x205E: "LE Generate DHKey v2",
    0x205F: "LE Modify Sleep Clock Accuracy",
    0x2060: "LE Read Buffer Size v2",
    0x2061: "LE Read ISO TX Sync",
    0x2062: "LE Set CIG Parameters",
    0x2063: "LE Set CIG Parameters Test",
    0x2064: "LE Create CIS",
    0x2065: "LE Remove CIG",
    0x2066: "LE Accept CIS Request",
    0x2067: "LE Reject CIS Request",
    0x2068: "LE Create BIG",
    0x2069: "LE Create BIG Test",
    0x206A: "LE Terminate BIG",
    0x206B: "LE BIG Create Sync",
    0x206C: "LE BIG Terminate Sync",
    0x206D: "LE Request Peer SCA",
    0x206E: "LE Setup ISO Data Path",
    0x206F: "LE Remove ISO Data Path",
    0x2070: "LE ISO Transmit Test",
    0x2071: "LE ISO Receive Test",
    0x2072: "LE ISO Read Test Counters",
    0x2073: "LE ISO Test End",
    0x2074: "LE Set Host Feature",
    0x2075: "LE Read ISO Link Quality",
    0x2076: "LE Enhanced Read Transmit Power Level",
    0x2077: "LE Read Remote Transmit Power Level",
    0x2078: "LE Set Path Loss Reporting Parameters",
    0x2079: "LE Set Path Loss Reporting Enable",
    0x207A: "LE Set Transmit Power Reporting Enable",
    0x207B: "LE Transmitter Test v4",
    0x207C: "LE Set Data Related Address Changes",
    0x207D: "LE Set Default Subrate",
    0x207E: "LE Subrate Request",
    # Android / vendor opcodes commonly seen in AOSP logs
    0xFC1E: "Vendor: MSFT Intel",
    0xFD30: "Vendor: MSFT MediaTek",
    0xFD53: "Vendor: LE Get Vendor Capabilities",
    0xFD54: "Vendor: LE Multi Advertising",
    0xFD56: "Vendor: LE Batch Scan",
    0xFD57: "Vendor: LE Advertising Filter",
    0xFD59: "Vendor: LE Energy Info",
    0xFD5A: "Vendor: LE Extended Scan Parameters",
    0xFD5B: "Vendor: Controller Debug Info",
    0xFD5D: "Vendor: Controller A2DP Opcode",
    0xFD5E: "Vendor: Controller BQR",
    0xFD70: "Vendor: MSFT Qualcomm",
}

EVENTS = {
    0x01: "Inquiry Complete",
    0x02: "Inquiry Result",
    0x03: "Connection Complete",
    0x04: "Connection Request",
    0x05: "Disconnection Complete",
    0x06: "Authentication Complete",
    0x07: "Remote Name Request Complete",
    0x08: "Encryption Change v1",
    0x09: "Change Connection Link Key Complete",
    0x0A: "Link Key Type Changed (Central Link Key Complete)",
    0x0B: "Read Remote Supported Features Complete",
    0x0C: "Read Remote Version Information Complete",
    0x0D: "QoS Setup Complete",
    0x0E: "Command Complete",
    0x0F: "Command Status",
    0x10: "Hardware Error",
    0x11: "Flush Occurred",
    0x12: "Role Change",
    0x13: "Number Of Completed Packets",
    0x14: "Mode Change",
    0x15: "Return Link Keys",
    0x16: "PIN Code Request",
    0x17: "Link Key Request",
    0x18: "Link Key Notification",
    0x19: "Loopback Command",
    0x1A: "Data Buffer Overflow",
    0x1B: "Max Slots Change",
    0x1C: "Read Clock Offset Complete",
    0x1D: "Connection Packet Type Changed",
    0x1E: "QoS Violation",
    0x1F: "Page Scan Mode Change",
    0x20: "Page Scan Repetition Mode Change",
    0x21: "Flow Specification Complete",
    0x22: "Inquiry Result With RSSI",
    0x23: "Read Remote Extended Features Complete",
    0x2C: "Synchronous Connection Complete",
    0x2D: "Synchronous Connection Changed",
    0x2E: "Sniff Subrating",
    0x2F: "Extended Inquiry Result",
    0x30: "Encryption Key Refresh Complete",
    0x31: "IO Capability Request",
    0x32: "IO Capability Response",
    0x33: "User Confirmation Request",
    0x34: "User Passkey Request",
    0x35: "Remote OOB Data Request",
    0x36: "Simple Pairing Complete",
    0x38: "Link Supervision Timeout Changed",
    0x39: "Enhanced Flush Complete",
    0x3B: "User Passkey Notification",
    0x3C: "Keypress Notification",
    0x3D: "Remote Host Supported Features Notification",
    0x3E: "LE Meta Event",
    0x40: "Physical Link Complete",
    0x41: "Channel Selected",
    0x42: "Disconnection Physical Link Complete",
    0x43: "Physical Link Loss Early Warning",
    0x44: "Physical Link Recovery",
    0x45: "Logical Link Complete",
    0x46: "Disconnection Logical Link Complete",
    0x47: "Flow Spec Modify Complete",
    0x48: "Number Of Completed Data Blocks",
    0x49: "AMP Start Test",
    0x4A: "AMP Test End",
    0x4B: "AMP Receiver Report",
    0x4C: "Short Range Mode Change Complete",
    0x4D: "AMP Status Change",
    0x4E: "Triggered Clock Capture",
    0x4F: "Synchronization Train Complete",
    0x50: "Synchronization Train Received",
    0x51: "Connectionless Peripheral Broadcast Receive",
    0x52: "Connectionless Peripheral Broadcast Timeout",
    0x53: "Truncated Page Complete",
    0x54: "Peripheral Page Response Timeout",
    0x55: "Connectionless Peripheral Broadcast Channel Map Change",
    0x56: "Inquiry Response Notification",
    0x57: "Authenticated Payload Timeout Expired",
    0x58: "SAM Status Change",
    0x59: "Encryption Change v2",
    0xFE: "Reserved / Bluetooth Logo Testing",
    0xFF: "Vendor-Specific",
}

LE_SUBEVENTS = {
    0x01: "LE Connection Complete",
    0x02: "LE Advertising Report",
    0x03: "LE Connection Update Complete",
    0x04: "LE Read Remote Features Complete",
    0x05: "LE Long Term Key Request",
    0x06: "LE Remote Connection Parameter Request",
    0x07: "LE Data Length Change",
    0x08: "LE Read Local P-256 Public Key Complete",
    0x09: "LE Generate DHKey Complete",
    0x0A: "LE Enhanced Connection Complete v1",
    0x0B: "LE Directed Advertising Report",
    0x0C: "LE PHY Update Complete",
    0x0D: "LE Extended Advertising Report",
    0x0E: "LE Periodic Advertising Sync Established v1",
    0x0F: "LE Periodic Advertising Report v1",
    0x10: "LE Periodic Advertising Sync Lost",
    0x11: "LE Scan Timeout",
    0x12: "LE Advertising Set Terminated",
    0x13: "LE Scan Request Received",
    0x14: "LE Channel Selection Algorithm",
    0x15: "LE Connectionless IQ Report",
    0x16: "LE Connection IQ Report",
    0x17: "LE CTE Request Failed",
    0x18: "LE Periodic Advertising Sync Transfer Received v1",
    0x19: "LE CIS Established v1",
    0x1A: "LE CIS Request",
    0x1B: "LE Create BIG Complete",
    0x1C: "LE Terminate BIG Complete",
    0x1D: "LE BIG Sync Established",
    0x1E: "LE BIG Sync Lost",
    0x1F: "LE Request Peer SCA Complete",
    0x20: "LE Path Loss Threshold",
    0x21: "LE Transmit Power Reporting",
    0x22: "LE BIGInfo Advertising Report",
    0x23: "LE Subrate Change",
    0x24: "LE Periodic Advertising Sync Established v2",
    0x25: "LE Periodic Advertising Report v2",
    0x26: "LE Periodic Advertising Sync Transfer Received v2",
    0x27: "LE Periodic Advertising Subevent Data Request",
    0x28: "LE Periodic Advertising Response Report",
    0x29: "LE Enhanced Connection Complete v2",
    0x2A: "LE CIS Established v2",
    0x2B: "LE Read All Remote Features Complete",
    0x2C: "LE CS Read Remote Supported Capabilities Complete v1",
    0x2D: "LE CS Read Remote FAE Table Complete",
    0x2E: "LE CS Security Enable Complete",
    0x2F: "LE CS Config Complete",
    0x30: "LE CS Procedure Enable Complete",
    0x31: "LE CS Subevent Result",
    0x32: "LE CS Subevent Result Continue",
    0x33: "LE CS Test End Complete",
    0x34: "LE Monitored Advertisers Report",
    0x35: "LE Frame Space Update Complete",
    0x36: "LE UTP Receive",
    0x37: "LE Connection Rate Change",
    0x38: "LE CS Read Remote Supported Capabilities Complete v2",
}

ATT_OPCODES = {
    0x01: "Error Response",
    0x02: "Exchange MTU Request",
    0x03: "Exchange MTU Response",
    0x04: "Find Information Request",
    0x05: "Find Information Response",
    0x06: "Find By Type Value Request",
    0x07: "Find By Type Value Response",
    0x08: "Read By Type Request",
    0x09: "Read By Type Response",
    0x0A: "Read Request",
    0x0B: "Read Response",
    0x0C: "Read Blob Request",
    0x0D: "Read Blob Response",
    0x0E: "Read Multiple Request",
    0x0F: "Read Multiple Response",
    0x10: "Read By Group Type Request",
    0x11: "Read By Group Type Response",
    0x12: "Write Request",
    0x13: "Write Response",
    0x16: "Prepare Write Request",
    0x17: "Prepare Write Response",
    0x18: "Execute Write Request",
    0x19: "Execute Write Response",
    0x1B: "Handle Value Notification",
    0x1D: "Handle Value Indication",
    0x1E: "Handle Value Confirmation",
    0x20: "Read Multiple Variable Length Request",
    0x21: "Read Multiple Variable Length Response",
    0x23: "Multiple Handle Value Notification",
    0x52: "Write Command",
    0xD2: "Signed Write Command",
}

ATT_ERRORS = {
    0x01: "Invalid Handle",
    0x02: "Read Not Permitted",
    0x03: "Write Not Permitted",
    0x04: "Invalid PDU",
    0x05: "Insufficient Authentication",
    0x06: "Request Not Supported",
    0x07: "Invalid Offset",
    0x08: "Insufficient Authorization",
    0x09: "Prepare Queue Full",
    0x0A: "Attribute Not Found",
    0x0B: "Attribute Not Long",
    0x0C: "Insufficient Encryption Key Size",
    0x0D: "Invalid Attribute Value Length",
    0x0E: "Unlikely Error",
    0x0F: "Insufficient Encryption",
    0x10: "Unsupported Group Type",
    0x11: "Insufficient Resources",
    0x12: "Database Out Of Sync",
    0x13: "Value Not Allowed",
    0xFD: "Improper Client Characteristic Configuration Descriptor",
    0xFE: "Procedure Already In Progress",
    0xFF: "Out Of Range",
}

SMP_OPCODES = {
    0x01: "Pairing Request",
    0x02: "Pairing Response",
    0x03: "Pairing Confirm",
    0x04: "Pairing Random",
    0x05: "Pairing Failed",
    0x06: "Encryption Information",
    0x07: "Central Identification (Master Identification)",
    0x08: "Identity Information",
    0x09: "Identity Address Information",
    0x0A: "Signing Information",
    0x0B: "Security Request",
    0x0C: "Pairing Public Key",
    0x0D: "Pairing DHKey Check",
    0x0E: "Pairing Keypress Notification",
}

SMP_ERRORS = {
    0x01: "Passkey Entry Failed",
    0x02: "OOB Not Available",
    0x03: "Authentication Requirements",
    0x04: "Confirm Value Failed",
    0x05: "Pairing Not Supported",
    0x06: "Encryption Key Size",
    0x07: "Command Not Supported",
    0x08: "Unspecified Reason",
    0x09: "Repeated Attempts",
    0x0A: "Invalid Parameters",
    0x0B: "DHKey Check Failed",
    0x0C: "Numeric Comparison Failed",
    0x0D: "BR/EDR Pairing In Progress",
    0x0E: "Cross-Transport Key Derivation Not Allowed",
}

L2CAP_SIGNALING = {
    0x01: "Command Reject",
    0x02: "Connection Request",
    0x03: "Connection Response",
    0x04: "Configure Request",
    0x05: "Configure Response",
    0x06: "Disconnection Request",
    0x07: "Disconnection Response",
    0x08: "Echo Request",
    0x09: "Echo Response",
    0x0A: "Information Request",
    0x0B: "Information Response",
    0x0C: "Create Channel Request",
    0x0D: "Create Channel Response",
    0x0E: "Move Channel Request",
    0x0F: "Move Channel Response",
    0x10: "Move Channel Confirmation",
    0x11: "Move Channel Confirmation Response",
    0x12: "Connection Parameter Update Request",
    0x13: "Connection Parameter Update Response",
    0x14: "LE Credit Based Connection Request",
    0x15: "LE Credit Based Connection Response",
    0x16: "LE Flow Control Credit",
    0x17: "Credit Based Connection Request",
    0x18: "Credit Based Connection Response",
    0x19: "Credit Based Reconfigure Request",
    0x1A: "Credit Based Reconfigure Response",
}

PSM_NAMES = {
    0x0001: "SDP",
    0x0003: "RFCOMM",
    0x0005: "TCS BIN",
    0x0007: "BNEP",
    0x0009: "HID Control",
    0x000B: "HID Interrupt",
    0x000D: "UPnP",
    0x000F: "AVCTP",
    0x0011: "AVDTP",
    0x0013: "AVDTP Browsing",
    0x0015: "CMTP",
    0x0017: "MCAP Control",
    0x0019: "MCAP Data",
    0x001B: "L2CAP Test",
    0x001D: "ATT (LE)",
    0x001F: "ATT (BR/EDR)",
    0x0021: "IPSP",
    0x0023: "OTS",
    0x0027: "EATT",
}

L2CAP_RESULTS = {
    0x0000: "Success",
    0x0001: "Pending",
    0x0002: "PSM Not Supported",
    0x0003: "Security Block",
    0x0004: "No Resources",
    0x0005: "Controller ID Not Supported",
    0x0006: "Invalid Source CID",
    0x0007: "Source CID Already Allocated",
    0x0008: "Unacceptable Parameters",
}

L2CAP_LE_RESULTS = {
    0x0000: "Success",
    0x0002: "LE_PSM Not Supported",
    0x0004: "No Resources",
    0x0005: "Insufficient Authentication",
    0x0006: "Insufficient Authorization",
    0x0007: "Insufficient Encryption Key Size",
    0x0008: "Insufficient Encryption",
    0x0009: "Invalid Source CID / Some Refused",
    0x000A: "Source CID Already Allocated / Some Refused",
    0x000B: "Unacceptable Parameters / All Refused",
    0x000C: "Invalid Parameters / All Refused",
}

L2CAP_CONF_RESULTS = {
    0x0000: "Success",
    0x0001: "Unacceptable Parameters",
    0x0002: "Rejected",
    0x0003: "Unknown Options",
    0x0004: "Pending",
    0x0005: "Flow Spec Rejected",
}

L2CAP_REJECT_REASONS = {
    0x0000: "Command Not Understood",
    0x0001: "Signaling MTU Exceeded",
    0x0002: "Invalid CID In Request",
}

HCI_STATUS = {
    0x00: "Success",
    0x01: "Unknown HCI Command",
    0x02: "Unknown Connection Identifier",
    0x03: "Hardware Failure",
    0x04: "Page Timeout",
    0x05: "Authentication Failure",
    0x06: "PIN or Key Missing",
    0x07: "Memory Capacity Exceeded",
    0x08: "Connection Timeout",
    0x09: "Connection Limit Exceeded",
    0x0A: "Synchronous Connection Limit To A Device Exceeded",
    0x0B: "Connection Already Exists",
    0x0C: "Command Disallowed",
    0x0D: "Connection Rejected due to Limited Resources",
    0x0E: "Connection Rejected Due To Security Reasons",
    0x0F: "Connection Rejected due to Unacceptable BD_ADDR",
    0x10: "Connection Accept Timeout Exceeded",
    0x11: "Unsupported Feature or Parameter Value",
    0x12: "Invalid HCI Command Parameters",
    0x13: "Remote User Terminated Connection",
    0x14: "Remote Device Terminated due to Low Resources",
    0x15: "Remote Device Terminated due to Power Off",
    0x16: "Connection Terminated By Local Host",
    0x17: "Repeated Attempts",
    0x18: "Pairing Not Allowed",
    0x19: "Unknown LMP PDU",
    0x1A: "Unsupported Remote Feature",
    0x1B: "SCO Offset Rejected",
    0x1C: "SCO Interval Rejected",
    0x1D: "SCO Air Mode Rejected",
    0x1E: "Invalid LMP Parameters",
    0x1F: "Unspecified Error",
    0x20: "Unsupported LMP Parameter Value",
    0x21: "Role Change Not Allowed",
    0x22: "LMP Response Timeout",
    0x23: "LMP Error Transaction Collision",
    0x24: "LMP PDU Not Allowed",
    0x25: "Encryption Mode Not Acceptable",
    0x26: "Link Key Cannot Be Changed",
    0x27: "Requested QoS Not Supported",
    0x28: "Instant Passed",
    0x29: "Pairing With Unit Key Not Supported",
    0x2A: "Different Transaction Collision",
    0x2C: "QoS Unacceptable Parameter",
    0x2D: "QoS Rejected",
    0x2E: "Channel Classification Not Supported",
    0x2F: "Insufficient Security",
    0x30: "Parameter Out Of Mandatory Range",
    0x32: "Role Switch Pending",
    0x34: "Reserved Slot Violation",
    0x35: "Role Switch Failed",
    0x36: "Extended Inquiry Response Too Large",
    0x37: "Secure Simple Pairing Not Supported By Host",
    0x38: "Host Busy - Pairing",
    0x39: "Connection Rejected due to No Suitable Channel Found",
    0x3A: "Controller Busy",
    0x3B: "Unacceptable Connection Parameters",
    0x3C: "Directed Advertising Timeout",
    0x3D: "Connection Terminated due to MIC Failure",
    0x3E: "Connection Failed to be Established",
    0x3F: "MAC Connection Failed",
    0x40: "Coarse Clock Adjustment Rejected",
    0x41: "Type 0 Submap Not Defined",
    0x42: "Unknown Advertising Identifier",
    0x43: "Limit Reached",
    0x44: "Operation Cancelled by Host",
    0x45: "Packet Too Long",
}

# Command Complete return parameters after the status byte.
# opcode -> (struct format, field names); all little-endian.
COMMAND_COMPLETE_RETURNS = {
    0x1001: ("<BHBHH", ("hci_version", "hci_revision", "lmp_version",
                        "manufacturer", "lmp_subversion")),
    0x1002: ("<64s", ("supported_commands",)),
    0x1003: ("<Q", ("lmp_features",)),
    0x1004: ("<BBQ", ("page", "max_page", "extended_features")),
    0x1005: ("<HBHH", ("acl_mtu", "sco_mtu", "acl_max_pkt", "sco_max_pkt")),
    0x1009: ("<6s", ("bd_addr",)),
    0x100A: ("<HHH", ("max_acl_len", "block_len", "total_blocks")),
    0x2002: ("<HB", ("le_acl_mtu", "le_acl_max_pkt")),
    0x2060: ("<HBHB", ("le_acl_mtu", "le_acl_max_pkt", "iso_mtu", "iso_max_pkt")),
    0x2003: ("<Q", ("le_features",)),
    0x201C: ("<Q", ("le_states",)),
    0x2023: ("<HH", ("tx_octets", "tx_time")),
    0x202F: ("<HHHH", ("max_tx_octets", "max_tx_time",
                       "max_rx_octets", "max_rx_time")),
    0x2030: ("<HBB", ("handle", "tx_phy", "rx_phy")),
    0x204B: ("<bb", ("min_tx_dbm", "max_tx_dbm")),
    0x203A: ("<H", ("max_adv_data_len",)),
    0x203B: ("<B", ("num_sets",)),
    0x200F: ("<B", ("size",)),
    0x202A: ("<B", ("size",)),
    0x204A: ("<B", ("size",)),
    0x2015: ("<H5s", ("handle", "channel_map")),
    0x202B: ("<6s", ("address",)),
    0x202C: ("<6s", ("address",)),
    0x2061: ("<HHI3s", ("handle", "seq", "timestamp", "time_offset")),
}


def command_name(opcode: int) -> str:
    name = COMMANDS.get(opcode)
    if name:
        return name
    ogf, ocf = split_opcode(opcode)
    return "%s / OCF 0x%03X" % (ogf_name(ogf), ocf)


def event_name(code: int) -> str:
    return EVENTS.get(code, "Event 0x%02X" % code)


def le_subevent_name(code: int) -> str:
    return LE_SUBEVENTS.get(code, "LE Subevent 0x%02X" % code)


def att_name(opcode: int) -> str:
    return ATT_OPCODES.get(opcode, "ATT 0x%02X" % opcode)


def smp_name(opcode: int) -> str:
    return SMP_OPCODES.get(opcode, "SMP 0x%02X" % opcode)


def signaling_name(code: int) -> str:
    return L2CAP_SIGNALING.get(code, "Signaling 0x%02X" % code)


def psm_name(psm: int) -> str:
    return PSM_NAMES.get(psm, "PSM 0x%04X" % psm)


def status_name(code: int) -> str:
    return HCI_STATUS.get(code, "Status 0x%02X" % code)


def att_error_name(code: int) -> str:
    return ATT_ERRORS.get(code, "ATT Error 0x%02X" % code)


def smp_error_name(code: int) -> str:
    return SMP_ERRORS.get(code, "SMP Error 0x%02X" % code)


def parse_command_complete_returns(opcode: int, data: bytes):
    """Best-effort decode of Command Complete return parameters (status removed)."""
    entry = COMMAND_COMPLETE_RETURNS.get(opcode)
    if entry is None:
        return ()
    fmt, names = entry
    try:
        size = struct.calcsize(fmt)
        if len(data) < size:
            return ()
        values = struct.unpack_from(fmt, data)
    except struct.error:
        return ()
    fields = []
    for name, value in zip(names, values):
        if name == "bd_addr" and isinstance(value, bytes) and len(value) == 6:
            fields.append((name, ":".join("%02X" % b for b in reversed(value))))
        elif isinstance(value, bytes):
            fields.append((name, value.hex().upper()))
        else:
            fields.append((name, str(value)))
    return tuple(fields)


def subtype_name(category: int, subtype: int) -> str:
    try:
        cat = PacketCategory(category)
    except ValueError:
        return ""
    if cat is PacketCategory.COMMAND:
        return command_name(subtype)
    if cat is PacketCategory.EVENT:
        return event_name(subtype)
    if cat is PacketCategory.ACL_ATT:
        return att_name(subtype)
    if cat is PacketCategory.ACL_SMP:
        return smp_name(subtype)
    if cat is PacketCategory.ACL_L2CAP_SIGNALING:
        return signaling_name(subtype)
    return ""
