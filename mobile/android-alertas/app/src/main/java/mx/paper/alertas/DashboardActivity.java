package mx.paper.alertas;

import android.app.Activity;
import android.os.Bundle;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.Uri;
import android.net.http.SslError;
import android.webkit.SslErrorHandler;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.net.URI;

/** Original dashboard, authenticated independently; no JS bridge and no certificate bypass. */
public final class DashboardActivity extends Activity {
    private WebView web;
    private LinearLayout root;
    private String origin;
    private TextView status;
    @Override protected void onCreate(Bundle state){super.onCreate(state);Ui.blank(this);}
    @Override protected void onResume(){super.onResume();Ui.unlock(this,()->{if(root!=null)setContentView(root);else setup();});}
    private void setup(){
        LinearLayout col=Ui.screen(this);
        Button home=Ui.button(this,"← Volver a la app",3);home.setOnClickListener(v->finish());col.addView(home);
        col.addView(Ui.title(this,"Panel completo (avanzado)"));
        col.addView(Ui.text(this,"Consulta el mismo panel de la computadora. Sus datos y controles proceden del servidor; inicia sesión con la contraseña del dashboard.",14,Ui.MUTED,false));
        EditText url=new EditText(this);url.setTextColor(Ui.TEXT);url.setSingleLine(true);
        url.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
        url.setHintTextColor(Ui.MUTED);url.setHint("https://tu-direccion-privada");
        url.setText(getPreferences(MODE_PRIVATE).getString("dashboard_url",""));col.addView(url);
        TextView error=Ui.text(this,"",13,Ui.DANGER,false);
        Button open=Ui.button(this,"Abrir conexión segura",true);open.setOnClickListener(v->{try{String checked=validUrl(url.getText().toString().trim());
            getPreferences(MODE_PRIVATE).edit().putString("dashboard_url",checked).apply();open(checked);
        }catch(Exception e){error.setText("Usa una dirección HTTPS sin usuario ni contraseña en la URL.");}});col.addView(open);
        Button usb=Ui.button(this,"Abrir por el cable USB",false);usb.setOnClickListener(v->open(Net.BASE));col.addView(usb);col.addView(error);
        col.addView(Ui.text(this,"Abre el panel web original con su propia contraseña: por el cable USB («Reabrir túnel USB» en el dashboard) o por una dirección HTTPS privada tuya. Para consultar el bot fuera de casa no hace falta: usa las secciones de la app (dashboard remoto cifrado).",13,Ui.MUTED,false));
    }
    static String validUrl(String input)throws Exception{
        URI u=new URI(input);if(!"https".equals(u.getScheme())||u.getHost()==null||u.getUserInfo()!=null||u.getRawQuery()!=null||u.getRawFragment()!=null||(!u.getPath().isEmpty()&&!"/".equals(u.getPath())))throw new Exception("URL");
        return u.getScheme()+"://"+u.getRawAuthority();
    }
    private void open(String url){
        origin=url;root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);root.setBackgroundColor(Ui.BG);Ui.insets(root);
        LinearLayout tools=new LinearLayout(this);
        Button back=Ui.button(this,"← App",false),refresh=Ui.button(this,"Actualizar",false),config=Ui.button(this,"Conexión",false);
        for(Button b:new Button[]{back,refresh,config})tools.addView(b,new LinearLayout.LayoutParams(0,Ui.dp(this,48),1));
        root.addView(tools);status=Ui.text(this,"Conectando con tu computadora…",12,Ui.MUTED,false);root.addView(status);
        web=new WebView(this);web.setBackgroundColor(Ui.BG);web.getSettings().setJavaScriptEnabled(true);web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);web.getSettings().setAllowContentAccess(false);web.getSettings().setMixedContentMode(android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        web.getSettings().setJavaScriptCanOpenWindowsAutomatically(false);web.setWebContentsDebuggingEnabled(false);
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest request){Uri target=request.getUrl(),base=Uri.parse(origin);
                if(base.getScheme().equals(target.getScheme())&&base.getHost().equals(target.getHost())&&base.getPort()==target.getPort())return false;
                if("https".equals(target.getScheme())&&request.isForMainFrame())try{startActivity(new Intent(Intent.ACTION_VIEW,target));}catch(Exception ignored){}
                return true;}
            @Override public void onPageFinished(WebView view,String page){status.setText("Panel de la computadora · comprueba la hora de los datos dentro del dashboard");}
            @Override public void onReceivedSslError(WebView view,SslErrorHandler handler,SslError error){handler.cancel();status.setText("Certificado no válido. Revisa la conexión HTTPS; no se ha omitido la protección.");}
            @Override public void onReceivedError(WebView view,WebResourceRequest request,android.webkit.WebResourceError error){if(request.isForMainFrame())status.setText("Sin conexión. Comprueba que el bot y la conexión elegida estén activos.");}
        });
        root.addView(web,new LinearLayout.LayoutParams(-1,0,1));back.setOnClickListener(v->finish());refresh.setOnClickListener(v->web.reload());
        config.setOnClickListener(v->{web.destroy();web=null;root=null;setup();});setContentView(root);web.loadUrl(url);
    }
    @Override protected void onPause(){super.onPause();Ui.paused();}
    @Override protected void onDestroy(){if(web!=null)web.destroy();super.onDestroy();}
}
