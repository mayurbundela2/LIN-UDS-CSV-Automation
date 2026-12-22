/*
 * LIN UDS CLI bridge for Microchip LIN Library API Demo.
 * Uses the same USBHID4Controller -> LINdll setup and command APIs
 * demonstrated in LIN_Library_API_Demo.java.
 */
import lindllresource.LINdll;
import lindllresource.model.LINWorkingFrame;
import com.microchip.mcu8.communications.controllers.USBHID4Controller;
import com.microchip.mcu8.communications.core.Controller;
import exceptions.CommandFailureException;
import javafx.collections.ListChangeListener;
import javax.xml.bind.ValidationException;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.Locale;

public class LinApiBridge {
    private static final BlockingQueue<String> frames = new LinkedBlockingQueue<String>();
    private static LINdll lin;
    private static Controller usb;

    private static int pid(int id) {
        int id0=id&1, id1=(id>>1)&1, id2=(id>>2)&1;
        int id3=(id>>3)&1, id4=(id>>4)&1, id5=(id>>5)&1;
        int p0=id0^id1^id2^id4;
        int p1=1^(id1^id3^id4^id5);
        return (id&0x3f)|(p0<<6)|(p1<<7);
    }

    private static byte[] hexBytes(String s) {
        String clean=s.replace(" ","").replace(":","").replace("-","");
        if ((clean.length() & 1) != 0) throw new IllegalArgumentException("Odd number of hex digits");
        byte[] out=new byte[clean.length()/2];
        for(int i=0;i<out.length;i++) out[i]=(byte)Integer.parseInt(clean.substring(2*i,2*i+2),16);
        return out;
    }

    private static String toHex(byte[] data) {
        StringBuilder b=new StringBuilder();
        for(byte x:data) {
            if(b.length()>0) b.append(' ');
            b.append(String.format(Locale.ROOT,"%02X",x&0xff));
        }
        return b.toString();
    }

    private static void init(int baud) throws Exception {
        usb = new USBHID4Controller("A04");
        lin = new LINdll(usb);
        lin.getModel().readLINFrames.addListener(new ListChangeListener<LINWorkingFrame>() {
            @Override public void onChanged(Change<? extends LINWorkingFrame> change) {
                while(change.next()) {
                    for(LINWorkingFrame f: change.getAddedSubList()) {
                        if(f == null || f.FrameInfo == null) continue;
                        int framePid=f.FrameInfo.FrameID & 0xff;
                        int err=f.FrameInfo.m_OnReceive_error;
                        byte[] d=f.FrameInfo.FrameData;
                        String line="FRAME|"+String.format(Locale.ROOT,"%02X",framePid)+"|"+toHex(d)+"|"+err;
                        frames.offer(line);
                    }
                }
            }
        });
        lin.startReadContinuos();
        lin.getController().getCommandFactory().getConfigurePICKitSerial().execute(10,true);
        lin.getController().getCommandFactory().getSet_Buffer_Flush_Parameters().execute(true,true,(byte)10,10);
        lin.getController().getCommandFactory().getChangeLINBaudRate().execute(baud);
        System.out.println("READY");
        System.out.flush();
    }

    public static void main(String[] args) {
        try {
            int baud=args.length>0?Integer.parseInt(args[0]):19200;
            init(baud);
            BufferedReader in=new BufferedReader(new InputStreamReader(System.in));
            String line;
            while((line=in.readLine())!=null) {
                try {
                    String[] p=line.trim().split("\\|", -1);
                    if(p[0].equals("TX") && p.length==3) {
                        int frameId=Integer.parseInt(p[1],16)&0x3f;
                        frames.clear(); // discard stale frames before a new diagnostic transaction
                        byte[] data=hexBytes(p[2]);
                        int checksum=0;
                        for(int i=0;i<data.length;i++) {
                            checksum += data[i]&0xff;
                            if(checksum>=256) checksum-=255;
                        }
                        byte[] withChecksum=new byte[data.length+1];
                        System.arraycopy(data,0,withChecksum,0,data.length);
                        withChecksum[data.length]=(byte)(~checksum);
                        lin.getController().getCommandFactory().getTransmitCommand().execute(withChecksum,pid(frameId));
                        System.out.println("TX_OK");
                    } else if(p[0].equals("POLL") && p.length==2) {
                        long ms=Long.parseLong(p[1]);
                        String f=frames.poll(ms,java.util.concurrent.TimeUnit.MILLISECONDS);
                        System.out.println(f==null?"NONE":f);
                    } else if(p[0].equals("QUIT")) {
                        break;
                    } else {
                        System.out.println("ERROR|Unknown command");
                    }
                } catch(Exception e) {
                    System.out.println("ERROR|"+e.getClass().getSimpleName()+":"+String.valueOf(e.getMessage()).replace('|','/'));
                }
                System.out.flush();
            }
        } catch(Exception e) {
            System.out.println("FATAL|"+e.getClass().getSimpleName()+":"+String.valueOf(e.getMessage()).replace('|','/'));
            System.out.flush();
        } finally {
            try { if(lin!=null) lin.stopReadContinuos(); } catch(Exception ignored) {}
            try { if(usb!=null) usb.Disconnect(); } catch(Exception ignored) {}
        }
    }
}
