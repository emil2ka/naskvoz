// Настройки рендера Remotion: системный Chrome (в нём есть шрифт SF Pro, как в программе), JPEG-кадры высокого качества.
import { Config } from '@remotion/cli/config';
Config.setBrowserExecutable('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');
Config.setChromeMode('chrome-for-testing');
Config.setVideoImageFormat('jpeg');
Config.setJpegQuality(95);
Config.setPublicDir('out/public');
Config.setConcurrency(6);
